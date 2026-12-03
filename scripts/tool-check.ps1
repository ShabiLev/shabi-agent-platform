$items = @(
  @{Name="git"; Cmds=@("git")}, @{Name="gh"; Cmds=@("gh")}, @{Name="node"; Cmds=@("node")},
  @{Name="python"; Cmds=@("python","py")}, @{Name="context7"; Cmds=@("ctx7")},
  @{Name="playwright"; Cmds=@("playwright-cli","playwright")}, @{Name="skillui"; Cmds=@("skillui")},
  @{Name="docker"; Cmds=@("docker")}, @{Name="strix"; Cmds=@("strix")}
)
foreach ($item in $items) {
  $found=$false
  foreach ($cmd in $item.Cmds) {
    if (Get-Command $cmd -ErrorAction SilentlyContinue) { Write-Host ("{0,-15} PASS ({1})" -f $item.Name,$cmd) -ForegroundColor Green; $found=$true; break }
  }
  if (-not $found) { Write-Host ("{0,-15} NOT FOUND" -f $item.Name) -ForegroundColor Yellow }
}
