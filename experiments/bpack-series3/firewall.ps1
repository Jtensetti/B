param([Parameter(Mandatory=$true)][string]$Images)
$ErrorActionPreference = 'Stop'
Set-NetFirewallProfile -Profile Domain,Public,Private -Enabled True
if (@(Get-NetFirewallProfile | Where-Object { $_.Enabled -ne $true }).Count -ne 0) {
    throw 'One or more firewall profiles are disabled'
}
$paths = Get-Content -Raw -LiteralPath $Images | ConvertFrom-Json
foreach ($path in $paths) {
    $rule = New-NetFirewallRule -DisplayName "B series 3 offline" -Group "B series 3" -Program $path -Direction Outbound -Action Block -Profile Any
    if ($rule.Enabled -ne 'True' -or $rule.Action -ne 'Block') { throw "Inactive rule for $path" }
}
# This is a disposable runner. Leave these program-specific rules in force until the
# job is destroyed, including if the test process or artifact uploader is interrupted.
