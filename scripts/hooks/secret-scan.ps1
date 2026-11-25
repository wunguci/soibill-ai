# Blocks `git commit` when staged changes contain AWS key patterns.
$in = [Console]::In.ReadToEnd()
if ($in -notmatch 'git\s+commit') { exit 0 }
$diff = git diff --cached 2>$null | Out-String
if ($diff -match '(AKIA|ASIA)[0-9A-Z]{16}|aws_secret_access_key\s*[=:]') {
  [Console]::Error.WriteLine('Commit blocked: staged changes look like they contain an AWS key or secret. Move it to an environment variable.')
  exit 2
}
exit 0
