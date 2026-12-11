// SD repair check: compiles the firmware's own lastGoodByte() / endsWithLineFeed() / repairFiles() (sd_log.h) on the
// PC (g++) against a card kept in memory, run by host/tests/test_fw_sd_repair.py.
// What must hold (firmware 2.8): of a file that ends with a line feed only the last byte is read; a file left open by
// a power cut is cut after its last good line; the prepared file (512 zero bytes) and empty files are removed; the
// newest file gives back its pre-allocation even when it ends with a line feed.
// The card model follows exFAT as SdFat 2.1.2 shows it: fileSize() is the length written; the pre-allocation is a
// separate property that truncate() ends. A FAT32-like file (size = the pre-allocated length, zeros behind the data)
// is in the list too.
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <set>
#include <string>
#include <vector>
#define O_RDWR 2
char bootReport[160] = "", repairedName[32] = "";
int repairSeen = 0, repairRead = 0;
void wdtFeed() {}

std::map<std::string, std::string> card;           // name -> content (sorted, as a directory listing)
std::set<std::string> prealloc;                    // files that still hold their pre-allocated clusters
std::map<std::string, uint64_t> bytesRead;
struct FsFile {
  std::string name; uint64_t pos = 0; std::vector<std::string> names; size_t next = 0;
  bool open(const char* n, int = 0) {
    if (!strcmp(n, "/")) { names.clear(); for (auto& e : card) names.push_back(e.first); next = 0; return true; }
    if (!card.count(n)) return false;
    name = n; pos = 0; return true;
  }
  bool openNext(FsFile* d, int) { if (d->next >= d->names.size()) return false; name = d->names[d->next++]; pos = 0; return true; }
  void getName(char* b, size_t n) { snprintf(b, n, "%s", name.c_str()); }
  bool isDir() { return false; }
  uint64_t fileSize() { return card[name].size(); }
  void rewind() { pos = 0; }
  bool seekSet(uint64_t p) { if (p > card[name].size()) return false; pos = p; return true; }
  int read(char* b, size_t n) {
    const std::string& c = card[name]; if (pos >= c.size()) return 0;
    size_t k = c.size() - pos < n ? c.size() - pos : n; memcpy(b, c.data() + pos, k); pos += k; bytesRead[name] += k; return (int)k;
  }
  bool remove() { card.erase(name); prealloc.erase(name); return true; }
  bool truncate(uint64_t n) { card[name].resize(n); prealloc.erase(name); return true; }
  void close() {}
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
  std::string closed = frames(0, 500);                                   // closed by closeTrial()
  std::string cut = frames(0, 200) + "F,200,2000";                       // power lost while recording (exFAT): half a line
  std::string cutFat = frames(0, 100) + "F,100,10"; cutFat.resize(1 << 16, '\0');   // the same on FAT32: zeros behind
  std::string armed(512, '\0');                                          // prepared, nothing recorded
  std::string cutAtLine = frames(0, 50);                                 // power lost exactly after a line feed
  card = {{"TRIAL001.CSV", closed}, {"TRIAL002.CSV", cut}, {"TRIAL003.CSV", cutFat}, {"TRIAL004.CSV", ""},
          {"TRIAL005.CSV", closed}, {"TRIAL006.CSV", cutAtLine}, {"TRIAL007.CSV", armed}, {"NOTES.TXT", "hello"}};
  prealloc = {"TRIAL002.CSV", "TRIAL003.CSV", "TRIAL006.CSV", "TRIAL007.CSV"};
  repairFiles();
  check(card["TRIAL001.CSV"] == closed && card["TRIAL005.CSV"] == closed, "closed files unchanged");
  check(bytesRead["TRIAL001.CSV"] == 1 && bytesRead["TRIAL005.CSV"] == 1, "closed files: only the last byte read");
  check(card.count("TRIAL002.CSV") && card["TRIAL002.CSV"] == frames(0, 200), "file left open (exFAT): cut after its last good line");
  check(card.count("TRIAL003.CSV") && card["TRIAL003.CSV"] == frames(0, 100), "file left open (FAT32, zeros behind): cut after its last good line");
  check(!card.count("TRIAL004.CSV"), "empty file removed");
  check(!card.count("TRIAL007.CSV"), "prepared file (512 zero bytes) removed");
  check(card["TRIAL006.CSV"] == cutAtLine && bytesRead["TRIAL006.CSV"] == 1, "newest file ending with a line feed: not read, unchanged");
  check(prealloc.empty(), "no pre-allocation left on the card (also the newest file's)");
  check(card["NOTES.TXT"] == "hello" && bytesRead["NOTES.TXT"] == 0, "other files untouched");
  check(repairSeen == 7 && repairRead == 3, "counts: 7 TRIAL files seen, 3 read in full");
  check(!strcmp(repairedName, "TRIAL003.CSV"), "last repaired file named (for the 'R' download)");
  check(strstr(bootReport, "repaired 2 file(s) e.g. TRIAL002.CSV, removed 2 empty, read 3 of 7") != nullptr, bootReport);
  // a second start finds nothing left to repair: one byte per file
  bytesRead.clear(); repairSeen = repairRead = 0; repairFiles();
  uint64_t total = 0; for (auto& e : bytesRead) total += e.second;
  check(total == 5 && repairRead == 0 && repairSeen == 5, "second start: 5 files, one byte read of each");
  // a closed file with a broken line in the middle is no longer found (documented change from 2.7)
  card = {{"TRIAL001.CSV", frames(0, 10) + "garbage\n" + frames(11, 5).substr(24)}}; std::string before = card["TRIAL001.CSV"];
  repairFiles();
  check(card["TRIAL001.CSV"] == before, "damage in the middle of a file that ends with a line feed: left as it is (changed from 2.7)");
  printf(fails ? "%d FAILED\n" : "all passed\n", fails); return fails != 0;
}
