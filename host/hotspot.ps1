# Windows mobile hotspot: read its state, name and key; optionally switch off its power saving and turn it on.
# Called by hotspot.py (python). Prints one JSON object on stdout.
#
#   powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -File hotspot.ps1 [-Start] [-KeepOn]
#
# Uses the WinRT class Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager (Microsoft Learn, UWP API
# reference, read 2026-12-11): CreateFromConnectionProfile, TetheringOperationalState, ClientCount,
# GetCurrentAccessPointConfiguration (Ssid, Passphrase, Band), StartTetheringAsync, and since Windows 10 2004
# IsNoConnectionsTimeoutEnabled / DisableNoConnectionsTimeoutAsync ("tethering turns off automatically in 5 minutes
# after the last peer of the tethering connection goes away"; that is the "Power saving" switch of the Settings page).
# Windows PowerShell 5.1 (powershell.exe) is needed: PowerShell 7 cannot load WinRT types this way.
param([switch]$Start, [switch]$KeepOn)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8     # network names may be Korean
$out = [ordered]@{ ok = $false; state = ''; ssid = ''; passphrase = ''; band = ''; clients = $null;
                   max_clients = $null; timeout = $null; started = $false; kept_on = $false; error = '' }
try {
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $ext = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 }
    $asOp = $ext | Where-Object { $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
    $asAct = $ext | Where-Object { $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction' } | Select-Object -First 1
    function AwaitOp($op, [Type]$t) {
        $task = $asOp.MakeGenericMethod($t).Invoke($null, @($op)); [void]$task.Wait(60000); $task.Result }
    function AwaitAct($op) { $task = $asAct.Invoke($null, @($op)); [void]$task.Wait(60000) }

    $null = [Windows.Networking.Connectivity.NetworkInformation, Windows.Networking.Connectivity, ContentType = WindowsRuntime]
    $TM = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager, Windows.Networking.NetworkOperators, ContentType = WindowsRuntime]
    $RT = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringOperationResult, Windows.Networking.NetworkOperators, ContentType = WindowsRuntime]
    # the hotspot shares a connection: the internet one, else any connected profile (a lab PC may have no internet)
    $cp = [Windows.Networking.Connectivity.NetworkInformation]::GetInternetConnectionProfile()
    if ($null -eq $cp) {
        $cp = [Windows.Networking.Connectivity.NetworkInformation]::GetConnectionProfiles() |
            Where-Object { $_.GetNetworkConnectivityLevel() -ne 'None' } | Select-Object -First 1
    }
    if ($null -eq $cp) { throw 'no network connection to share: Windows starts the mobile hotspot only on top of a connection (LAN or WiFi)' }
    $tm = $TM::CreateFromConnectionProfile($cp)

    $cfg = $tm.GetCurrentAccessPointConfiguration()
    $out.ssid = "$($cfg.Ssid)"
    $out.passphrase = "$($cfg.Passphrase)"
    try { $out.band = "$($cfg.Band)" } catch { }                                            # Windows 11 and later
    $out.state = "$($tm.TetheringOperationalState)"
    try { $out.timeout = [bool]$TM::IsNoConnectionsTimeoutEnabled() } catch { $out.timeout = $null }   # before Windows 10 2004
    if ($KeepOn -and $out.timeout -eq $true) {
        AwaitAct ($TM::DisableNoConnectionsTimeoutAsync())
        $out.timeout = [bool]$TM::IsNoConnectionsTimeoutEnabled()
        $out.kept_on = -not $out.timeout
    }
    if ($Start -and $tm.TetheringOperationalState -ne 'On') {
        $r = AwaitOp ($tm.StartTetheringAsync()) $RT
        if ($r.Status -ne 'Success') {
            $msg = "$($r.Status)"; if ($r.AdditionalErrorMessage) { $msg += ": $($r.AdditionalErrorMessage)" }
            throw "Windows did not start the mobile hotspot ($msg)"
        }
        $out.started = $true
    }
    $out.state = "$($tm.TetheringOperationalState)"
    $out.clients = [int]$tm.ClientCount
    $out.max_clients = [int]$tm.MaxClientCount
    $out.ok = $true
} catch {
    $out.error = "$($_.Exception.Message)".Trim()
}
$out | ConvertTo-Json -Compress
