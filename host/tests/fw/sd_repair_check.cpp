// SD repair check: compiles the firmware's own lastGoodByte() / neverClosed() / repairFiles() (sd_log.h) on the PC
// (g++) against a card kept in memory, run by host/tests/test_fw_sd_repair.py.
// What must hold (firmware 2.8): a closed file is not read at all, a file that was never closed (it still has the
// pre-allocated size) is cut after its last good line, an empty prepared file is removed.
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <string>
#include <vector>
#define O_RDWR 2
const uint64_t SD_FILE_BYTES = 1 << 16;            // the firmware pre-allocates 256 MB; the logic only compares sizes
char bootReport[160] = "", repairedName[32] = "";
int repairSeen = 0, repairRead = 0;
void wdtFeed() {}

std::map<std::string, std::string> card;           // name -> content (sorted, as a directory listing)
std::map<std::string, uint64_t> bytesRead;
struct FsFile {
  std::string name; uint64_t pos = 0; bool dir = false, isOpen = false; std::vector<std::string> names; size_t next = 0;
  bool open(const char*) { dir = true; isOpen = true; names.clear(); for (auto& e : card) names.push_back(e.first); next = 0; return true; }
  bool openNext(FsFile* d, int) { if (d->next >= d->names.size()) return false; name = d->names[d->next++]; pos = 0; dir = false; isOpen = true; return true; }
  void getName(char* b, size_t n) { snprintf(b, n, "%s", name.c_str()); }
  bool isDir() { return false; }
  uint64_t fileSize() { return card[name].size(); }
  void rewind() { pos = 0; }
  int read(char* b, size_t n) {
    const std::string& c = card[name]; if (pos >= c.size()) return 0;
    size_t k = c.size() - pos < n ? c.size() - pos : n; memcpy(b, c.data() + pos, k); pos += k; bytesRead[name] += k; return (int)k;
  }
  bool remove() { card.erase(name); isOpen = false; return true; }
  bool truncate(uint64_t n) { card[name].resize(n); return true; }
  void close() { isOpen = false; }
};
#include "sd_region.inc"   // written by test_fw_sd_repair.py: sd_log.h from "// ---- repair after a power cut" up to armTrial()

int fails = 0;
void check(bool ok, const char* what) { printf("%s %s\n", ok ? "ok  " : "FAIL", what); if (!ok) fails++; }
std::string frames(int first, int n) {
  std::string s = "F,frame,t_us,T1_ok,T1_w\n"; char b[64];
  for (int i = 0; i < n; i++) { snprintf(b, sizeof b, "F,%d,%d,1,0.50000\n", first + i, (first + i) * 10000); s += b; }
  return s;
}
int main() {
  std::string closed = frames(0, 500);                                   // closed by closeTrial(): cut to its data
  std::string closedBadEnd = frames(0, 300) + "F,300,30";                // closed size, broken last line: was repaired by <= 2.7
  std::string cut = frames(0, 200); size_t good = cut.size();
  cut += "F,200,2000"; cut.resize(SD_FILE_BYTES, '\0');                  // power lost while recording: half a line, then zeros
  std::string armed(SD_FILE_BYTES, '\0');                                // prepared, nothing recorded
  card = {{"TRIAL001.CSV", closed}, {"TRIAL002.CSV", cut}, {"TRIAL003.CSV", armed}, {"TRIAL004.CSV", ""},
          {"TRIAL005.CSV", closedBadEnd}, {"NOTES.TXT", "hello"}};
  repairFiles();
  check(card.count("TRIAL001.CSV") && card["TRIAL001.CSV"] == closed, "closed file unchanged");
  check(bytesRead["TRIAL001.CSV"] == 0, "closed file not read (0 bytes)");
  check(card.count("TRIAL002.CSV") && card["TRIAL002.CSV"].size() == good && card["TRIAL002.CSV"] == frames(0, 200), "unclosed file cut after its last good line");
  check(!card.count("TRIAL003.CSV"), "prepared file without frames removed");
  check(!card.count("TRIAL004.CSV"), "empty file removed");
  check(card["TRIAL005.CSV"] == closedBadEnd && bytesRead["TRIAL005.CSV"] == 0, "closed-size file with a broken last line: left alone, not read (changed from 2.7)");
  check(card["NOTES.TXT"] == "hello" && bytesRead["NOTES.TXT"] == 0, "other files untouched");
  check(repairSeen == 5 && repairRead == 3, "counts: 5 TRIAL files seen, 3 read");
  check(!strcmp(repairedName, "TRIAL002.CSV"), "repaired file named");
  check(strstr(bootReport, "repaired 1 file(s) e.g. TRIAL002.CSV, removed 2 empty, read 3 of 5") != nullptr, bootReport);
  check(!neverClosed(1) && !neverClosed(SD_FILE_BYTES - 1) && neverClosed(SD_FILE_BYTES) && neverClosed(0), "neverClosed(): empty or pre-allocated size");
  // a second start finds nothing left to read
  bytesRead.clear(); repairSeen = repairRead = 0; repairFiles();
  uint64_t total = 0; for (auto& e : bytesRead) total += e.second;
  check(total == 0 && repairRead == 0 && repairSeen == 3, "second start: 3 files, none read");
  printf(fails ? "%d FAILED\n" : "all passed\n", fails); return fails != 0;
}
