param([Parameter(Mandatory=$true)][string]$Study)
$ErrorActionPreference = 'Stop'
# These rules apply only to the engine and product on a disposable hosted VM.
Set-NetFirewallProfile -Profile Domain,Public,Private -Enabled True
foreach ($image in 'permanence-engine.exe','permanence-product.exe') {
    $file = Join-Path $Study $image
    New-NetFirewallRule -DisplayName "Permanence offline $image" -Program $file -Direction Outbound -Action Block -Profile Any | Out-Null
    Set-ProcessMitigation -Name $image -Enable DisallowChildProcessCreation
}
