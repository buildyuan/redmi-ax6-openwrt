$ErrorActionPreference = 'Continue'
try {
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $null = [Windows.Networking.Connectivity.NetworkInformation, Windows.Networking.Connectivity, ContentType = WindowsRuntime]
    $null = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager, Windows.Networking.NetworkOperators, ContentType = WindowsRuntime]
    $null = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringAccessPointConfiguration, Windows.Networking.NetworkOperators, ContentType = WindowsRuntime]

    $prof = [Windows.Networking.Connectivity.NetworkInformation]::GetInternetConnectionProfile()
    Write-Output ("profile: " + $prof.ProfileName + "  |  " + $prof.NetworkAdapter.InterfaceId)

    $tm = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager]::CreateFromConnectionProfile($prof)
    Write-Output ("tethering state: " + $tm.TetheringOperationalState)
    Write-Output ("client count: " + $tm.ClientCount)

    $cfg = $tm.GetCurrentAccessPointConfiguration()
    Write-Output ("ssid: " + $cfg.Ssid + "  |  pass: " + $cfg.Passphrase + "  |  band: " + $cfg.Band + "  |  auth: " + $cfg.AuthAlgorithm)
}
catch {
    Write-Output ("ERR: " + $_.Exception.Message)
    Write-Output ($_.ScriptStackTrace)
}
