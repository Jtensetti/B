param([Parameter(Mandatory=$true)][string]$Study)
$ErrorActionPreference = 'Stop'
Set-NetFirewallProfile -Profile Domain,Public,Private -Enabled True
foreach ($image in 'permanence-engine.exe','permanence-product.exe') {
    New-NetFirewallRule -DisplayName "Offline 2 $image" -Program (Join-Path $Study $image) -Direction Outbound -Action Block -Profile Any | Out-Null
}
