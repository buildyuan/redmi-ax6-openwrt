$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$logDir = Join-Path $root 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir 'fix_hotspot.log'
"== fix_hotspot_admin (v4) ==" | Out-File -FilePath $log -Encoding utf8
try {
    # 热点网卡：可能拿着旧地址 192.168.137.x，也可能已经是 169.254.31.1
    $ip = Get-NetIPAddress -AddressFamily IPv4 |
        Where-Object { $_.IPAddress -like '192.168.137.*' -or $_.IPAddress -eq '169.254.31.1' } |
        Select-Object -First 1
    if (-not $ip) {
        "ERROR: hotspot adapter (192.168.137.x / 169.254.31.1) not found" | Out-File -FilePath $log -Append -Encoding utf8
        exit 1
    }
    $idx = $ip.InterfaceIndex
    "hotspot ifIndex = $idx  current IP = $($ip.IPAddress)" | Out-File -FilePath $log -Append -Encoding utf8

    # 只保证 169.254.31.1/24 存在，不再删除 192.168.137.1（删了热点会掉）
    $has = Get-NetIPAddress -InterfaceIndex $idx -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Where-Object { $_.IPAddress -eq '169.254.31.1' }
    if (-not $has) {
        New-NetIPAddress -InterfaceIndex $idx -IPAddress 169.254.31.1 -PrefixLength 24 | Out-Null
    }
    "169.254.31.1/24 ensured" | Out-File -FilePath $log -Append -Encoding utf8

    # 入站放行：TCP 80（fake_peer.py 取 token）、UDP 67（dhcp_peer.py 发租约）
    foreach ($r in @(
        @{ Name = 'AX6 fake peer 80';      Proto = 'TCP'; Port = 80 },
        @{ Name = 'AX6 fake peer dhcp 67'; Proto = 'UDP'; Port = 67 }
    )) {
        $rule = Get-NetFirewallRule -DisplayName $r.Name -ErrorAction SilentlyContinue
        if (-not $rule) {
            New-NetFirewallRule -DisplayName $r.Name -Direction Inbound -Protocol $r.Proto -LocalPort $r.Port -Action Allow -Profile Any | Out-Null
            "$($r.Name): inbound allow added" | Out-File -FilePath $log -Append -Encoding utf8
        } else {
            "$($r.Name): inbound allow exists" | Out-File -FilePath $log -Append -Encoding utf8
        }
    }

    # 放行来自 AX6 STA（169.254.31.2）的全部入站：可能被用到的有 ICMP echo、TCP 80 等探测
    # （1646 疑似就是 AX6 连上并拿到租约后探测对端可达性失败，Windows 默认拦截 ICMP echo）
    $all = Get-NetFirewallRule -DisplayName 'AX6 peer allow from STA' -ErrorAction SilentlyContinue
    if ($all) { Remove-NetFirewallRule -DisplayName 'AX6 peer allow from STA' -Confirm:$false -ErrorAction SilentlyContinue }
    New-NetFirewallRule -DisplayName 'AX6 peer allow from STA' -Direction Inbound -Protocol Any `
        -RemoteAddress 169.254.31.2 -Action Allow -Profile Any | Out-Null
    "inbound allow-from-169.254.31.2 rule set" | Out-File -FilePath $log -Append -Encoding utf8

    # 出站拦截：Windows 自带热点 DHCP（svchost 里的 ICS）发的 OFFER/ACK
    # 不拦它 AX6 会拿到 192.168.137.x 并报 1646；拦掉后由本机 dhcp_peer.py 发 169.254.31.2
    $blk = Get-NetFirewallRule -DisplayName 'AX6 block ICS dhcp reply' -ErrorAction SilentlyContinue
    if ($blk) { Remove-NetFirewallRule -DisplayName 'AX6 block ICS dhcp reply' -Confirm:$false -ErrorAction SilentlyContinue }
    New-NetFirewallRule -DisplayName 'AX6 block ICS dhcp reply' -Direction Outbound -Protocol UDP -LocalPort 67 `
        -Program "$env:SystemRoot\System32\svchost.exe" -Action Block -Profile Any | Out-Null
    "ICS dhcp outbound block rule set" | Out-File -FilePath $log -Append -Encoding utf8

    Get-NetIPAddress -InterfaceIndex $idx -AddressFamily IPv4 | Select-Object IPAddress, PrefixLength, AddressState | Format-Table -AutoSize | Out-String | Out-File -FilePath $log -Append -Encoding utf8
    "OK" | Out-File -FilePath $log -Append -Encoding utf8
}
catch {
    "EXCEPTION: " + $_.Exception.Message | Out-File -FilePath $log -Append -Encoding utf8
    exit 1
}
