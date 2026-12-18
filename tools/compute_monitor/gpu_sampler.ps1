# GPU / CPU / memory sampler for compute_monitor.py (Windows). Prints one JSON line per sample on stdout.
#
# Why a long-running PowerShell and not one call per sample: loading the performance-counter and DXGI code takes
# about a second, so it is done once (2026-12-18, juno). The GPU numbers are the same Windows "GPU Engine" counters
# Task Manager shows: per adapter and engine type the utilisation of all processes is summed, and the adapter's
# utilisation is the busiest engine type. That covers every GPU (the NVIDIA and the Intel Arc of juno), not only NVIDIA.
param([double]$Interval = 2.0)
$ErrorActionPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.Encoding]::UTF8

# Adapter names and memory sizes come from DXGI, keyed by the adapter LUID that the counter instance names carry.
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Collections.Generic;
public static class Dxgi {
  [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
  public struct DESC1 {
    [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 128)] public string Description;
    public uint VendorId, DeviceId, SubSysId, Revision;
    public UIntPtr DedicatedVideoMemory, DedicatedSystemMemory, SharedSystemMemory;
    public uint LuidLow; public int LuidHigh; public uint Flags;
  }
  [ComImport, Guid("770aae78-f26f-4dba-a829-253c83d1b387"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IFactory1 {
    void SetPrivateData(); void SetPrivateDataInterface(); void GetPrivateData(); void GetParent();
    void EnumAdapters(); void MakeWindowAssociation(); void GetWindowAssociation(); void CreateSwapChain();
    void CreateSoftwareAdapter();
    [PreserveSig] int EnumAdapters1(uint i, out IAdapter1 a);
    [PreserveSig] int IsCurrent();
  }
  [ComImport, Guid("29038f61-3839-4626-91fd-086879011a05"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IAdapter1 {
    void SetPrivateData(); void SetPrivateDataInterface(); void GetPrivateData(); void GetParent();
    void EnumOutputs(); void GetDesc(); void CheckInterfaceSupport();
    [PreserveSig] int GetDesc1(out DESC1 d);
  }
  [DllImport("dxgi.dll")] static extern int CreateDXGIFactory1(ref Guid riid, [MarshalAs(UnmanagedType.Interface)] out object f);
  public static List<DESC1> List() {
    var r = new List<DESC1>();
    Guid g = typeof(IFactory1).GUID; object o;
    if (CreateDXGIFactory1(ref g, out o) != 0) return r;
    var f = (IFactory1)o;
    for (uint i = 0; i < 16; i++) {
      IAdapter1 a;
      if (f.EnumAdapters1(i, out a) != 0) break;
      DESC1 d; if (a.GetDesc1(out d) == 0) r.Add(d);
    }
    return r;
  }
}
'@

$adapters = @{}
foreach ($d in [Dxgi]::List()) {
  if ($d.Flags -band 2) { continue }   # DXGI_ADAPTER_FLAG_SOFTWARE (Microsoft Basic Render Driver)
  $luid = ('luid_0x{0:X8}_0x{1:X8}' -f [uint32]$d.LuidHigh, $d.LuidLow)
  $adapters[$luid] = @{ luid = $luid; name = $d.Description.Trim(); vendor = $d.VendorId;
    dedicated_total = [double]$d.DedicatedVideoMemory.ToUInt64(); shared_total = [double]$d.SharedSystemMemory.ToUInt64() }
}

$names = @{}   # pid -> process name, cached
$catEng = New-Object Diagnostics.PerformanceCounterCategory('GPU Engine')
$catAdp = New-Object Diagnostics.PerformanceCounterCategory('GPU Adapter Memory')
$catPrc = New-Object Diagnostics.PerformanceCounterCategory('GPU Process Memory')
$cpuCounter = New-Object Diagnostics.PerformanceCounter('Processor', '% Processor Time', '_Total')
[void]$cpuCounter.NextValue()
$prev = @{}    # engine instance -> previous raw sample (utilisation is a rate: two samples are needed)
function LuidKey([string]$s) { $s.ToUpper().Replace('LUID_0X', 'luid_0x').Replace('_0X', '_0x') }

# Raw reads of whole counter categories, not Get-Counter: Get-Counter with wildcards used ~0.8 s of CPU per 2 s sample
# on juno (2026-12-18, 16 logical cores), measured with the sampler's TotalProcessorTime.
while ($true) {
  $t0 = Get-Date
  $eng = @{}; $proc = @{}; $mem = @{}; $now = @{}
  $util = $catEng.ReadCategory()['Utilization Percentage']
  if ($util) {
    foreach ($i in $util.Keys) {
      $cur = $util[$i].Sample; $now[$i] = $cur
      if (-not $prev.ContainsKey($i)) { continue }
      $v = [double][Diagnostics.CounterSample]::Calculate($prev[$i], $cur)
      if ($i -match '^pid_(\d+)_(luid_0x[0-9a-f]+_0x[0-9a-f]+)_phys_\d+_eng_\d+_engtype_(.*)$') {
        $pid_ = [int]$matches[1]; $l = LuidKey $matches[2]; $et = $matches[3].ToLower()
        if (-not $et) { $et = 'other' }   # the Arc has an engine without a type name; an empty JSON key breaks readers
        $k = "$l|$et"; $eng[$k] = $eng[$k] + $v
        $pk = "$pid_|$l"; if (-not $proc.ContainsKey($pk)) { $proc[$pk] = @{} }
        $proc[$pk][$et] = $proc[$pk][$et] + $v
      }
    }
  }
  $prev = $now
  $am = $catAdp.ReadCategory()
  foreach ($cn in @('Dedicated Usage', 'Shared Usage')) {
    $col = $am[$cn]; if (-not $col) { continue }
    foreach ($i in $col.Keys) {
      if ($i -match '^(luid_0x[0-9a-f]+_0x[0-9a-f]+)_phys') {
        $l = LuidKey $matches[1]
        if (-not $mem.ContainsKey($l)) { $mem[$l] = @{ dedicated = 0.0; shared = 0.0 } }
        if ($cn -eq 'Dedicated Usage') { $mem[$l].dedicated += [double]$col[$i].RawValue } else { $mem[$l].shared += [double]$col[$i].RawValue }
      }
    }
  }
  $pm = $catPrc.ReadCategory()['Dedicated Usage']
  if ($pm) {
    foreach ($i in $pm.Keys) {
      if ($i -match '^pid_(\d+)_(luid_0x[0-9a-f]+_0x[0-9a-f]+)_phys') {
        $pk = "$([int]$matches[1])|$(LuidKey $matches[2])"
        if (-not $proc.ContainsKey($pk)) { $proc[$pk] = @{} }
        $proc[$pk]['_mem'] = $proc[$pk]['_mem'] + [double]$pm[$i].RawValue
      }
    }
  }
  $cpu = [double]$cpuCounter.NextValue()
  $gpus = @()
  foreach ($l in $adapters.Keys) {
    $a = $adapters[$l]; $m = $mem[$l]
    if (-not $m) { continue }   # a second LUID of the same chip without counters (seen for the Arc on juno)
    $types = @{}
    foreach ($k in $eng.Keys) { if ($k.StartsWith("$l|")) { $types[$k.Substring($l.Length + 1)] = [math]::Round([math]::Min(100, $eng[$k]), 1) } }
    $u = 0.0; foreach ($v in $types.Values) { if ($v -gt $u) { $u = $v } }
    $gpus += @{ luid = $l; name = $a.name; vendor = $a.vendor; util = $u; engines = $types;
      dedicated_used = $m.dedicated; dedicated_total = $a.dedicated_total; shared_used = $m.shared; shared_total = $a.shared_total }
  }
  $procs = @()
  foreach ($pk in $proc.Keys) {
    $e = $proc[$pk]; $pid_ = [int]$pk.Split('|')[0]; $l = $pk.Split('|')[1]
    $u = 0.0; foreach ($k in $e.Keys) { if ($k -ne '_mem' -and $e[$k] -gt $u) { $u = $e[$k] } }
    $mb = [double]$e['_mem']
    if ($u -lt 0.5 -and $mb -lt 64MB) { continue }   # idle desktop processes are left out (lab threshold, no source)
    if (-not $names.ContainsKey($pid_)) { $names[$pid_] = (Get-Process -Id $pid_ -ErrorAction SilentlyContinue).ProcessName }
    $procs += @{ pid = $pid_; luid = $l; name = $names[$pid_]; util = [math]::Round([math]::Min(100, $u), 1); dedicated = $mb }
  }
  $os = Get-CimInstance Win32_OperatingSystem -Property FreePhysicalMemory, TotalVisibleMemorySize
  $out = @{ t = [DateTimeOffset]::Now.ToUnixTimeMilliseconds() / 1000.0; gpus = $gpus; procs = $procs; cpu = [math]::Round($cpu, 1);
    mem_total = [double]$os.TotalVisibleMemorySize * 1024; mem_used = ([double]$os.TotalVisibleMemorySize - [double]$os.FreePhysicalMemory) * 1024 }
  [Console]::Out.WriteLine(($out | ConvertTo-Json -Depth 5 -Compress))
  [Console]::Out.Flush()
  $rest = $Interval - ((Get-Date) - $t0).TotalSeconds
  if ($rest -gt 0) { Start-Sleep -Milliseconds ([int]($rest * 1000)) }
}
