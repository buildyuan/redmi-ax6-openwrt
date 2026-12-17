$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Networking.Connectivity.NetworkInformation, Windows.Networking.Connectivity, ContentType = WindowsRuntime]
$null = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager, Windows.Networking.NetworkOperators, ContentType = WindowsRuntime]
$null = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringAccessPointConfiguration, Windows.Networking.NetworkOperators, ContentType = WindowsRuntime]

$ext = [System.WindowsRuntimeSystemExtensions]
$mOp = $ext.GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
$mAct = $ext.GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction' } | Select-Object -First 1

function AwaitOp($op, $type) {
    $t = $mOp.MakeGenericMethod($type).Invoke($null, @($op))
    if (-not $t.Wait(30000)) { throw "async timeout" }
    return $t.Result
}
function AwaitAct($act) {
    $t = $mAct.Invoke($null, @($act))
    if (-not $t.Wait(30000)) { throw "async timeout" }
}

$prof = [Windows.Networking.Connectivity.NetworkInformation]::GetInternetConnectionProfile()
Write-Output ("source profile: " + $prof.ProfileName)
$tm = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager]::CreateFromConnectionProfile($prof)

$cfg = $tm.GetCurrentAccessPointConfiguration()
$cfg.Ssid = 'MEDIATEK-ARM-IS-GREAT'
$cfg.Passphrase = 'ARE-YOU-OK'
try { $cfg.Band = [Windows.Networking.NetworkOperators.TetheringWiFiBand]::Auto } catch { Write-Output ("band set err: " + $_.Exception.Message) }
AwaitAct $tm.ConfigureAccessPointAsync($cfg)
Write-Output "configured OK"

$res = AwaitOp ($tm.StartTetheringAsync()) ([Windows.Networking.NetworkOperators.NetworkOperatorTetheringOperationResult])
Write-Output ("start status: " + $res.Status + "  msg: " + $res.AdditionalErrorMessage)

$cfg2 = $tm.GetCurrentAccessPointConfiguration()
Write-Output ("now ssid: " + $cfg2.Ssid + "  pass: " + $cfg2.Passphrase)
Write-Output ("state: " + $tm.TetheringOperationalState)
