# Builds the store zips from an explicit list of files, so notes, the website (site/) and the server (server/)
# never end up in them. Run from anywhere: .\make-zip.ps1
#   fragrance-notes-<version>.zip          Chrome, Edge, Brave, Opera (Chrome Web Store)
#   fragrance-notes-<version>-firefox.zip  Firefox (addons.mozilla.org)
# manifest.json in the repo serves all browsers. The Chrome zip leaves out the parts only Firefox reads
# (background.scripts and browser_specific_settings): Chrome warns "'background.scripts' requires manifest version
# of 2 or lower" about them. Firefox keeps the full manifest.
# The zip entries are written here with '/' separators, as the ZIP format requires. (Compress-Archive in
# Windows PowerShell 5.1 writes 'icons\16.png' instead, which Chrome may not read.)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.IO.Compression, System.IO.Compression.FileSystem
$root = $PSScriptRoot
$manifestText = Get-Content (Join-Path $root 'manifest.json') -Raw -Encoding UTF8
$version = ($manifestText | ConvertFrom-Json).version

# The Chrome manifest: the same text without the Firefox-only lines (checked to still be valid JSON).
$chromeManifest = $manifestText `
  -replace ',\s*"scripts":\s*\[[^\]]*\]', '' `
  -replace ',\s*"browser_specific_settings":\s*\{[\s\S]*?\n  \}', ''
$check = $chromeManifest | ConvertFrom-Json
if ($check.background.scripts -or $check.browser_specific_settings -or -not $check.background.service_worker) {
  throw 'Could not remove the Firefox-only parts from the Chrome manifest'
}

# Everything the extension needs, and nothing else (manifest.json is added per browser below).
$include = @('LICENSE', 'fonts.css', 'base.css', '*.js', '*.html', 'icons', 'fonts')
$files = foreach ($pattern in $include) {
  foreach ($item in Get-Item (Join-Path $root $pattern)) {
    if ($item.PSIsContainer) { Get-ChildItem $item.FullName -Recurse -File } else { $item }
  }
}

$utf8 = New-Object System.Text.UTF8Encoding($false)
$builds = @(
  @{ Out = Join-Path (Split-Path $root -Parent) "fragrance-notes-$version.zip"; Manifest = $chromeManifest },
  @{ Out = Join-Path (Split-Path $root -Parent) "fragrance-notes-$version-firefox.zip"; Manifest = $manifestText }
)
foreach ($b in $builds) {
  if (Test-Path $b.Out) { Remove-Item $b.Out }
  $zip = [IO.Compression.ZipFile]::Open($b.Out, [IO.Compression.ZipArchiveMode]::Create)
  try {
    $entry = $zip.CreateEntry('manifest.json', [IO.Compression.CompressionLevel]::Optimal)
    $w = New-Object System.IO.StreamWriter($entry.Open(), $utf8)
    try { $w.Write($b.Manifest) } finally { $w.Dispose() }
    foreach ($f in $files | Sort-Object FullName -Unique) {
      $name = $f.FullName.Substring($root.Length).TrimStart('\', '/') -replace '\\', '/'
      [void][IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, $f.FullName, $name, [IO.Compression.CompressionLevel]::Optimal)
    }
  } finally {
    $zip.Dispose()
  }
  Write-Host "Made $($b.Out)"
}
Get-ChildItem ($builds | ForEach-Object { $_.Out }) | Select-Object Name, @{ n = 'KB'; e = { [math]::Round($_.Length / 1KB) } } | Format-Table -AutoSize
