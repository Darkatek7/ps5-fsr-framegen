# Menoli: gera a fonte do menu (16x32, 8 bits de cobertura por pixel) a partir da Consolas do Windows.
# Glyphs: ASCII 32..126 and Latin-1 160..255 (Portuguese accents). Output: font.bin (192 glyphs x 512 bytes).
Add-Type -AssemblyName System.Drawing
$W = 16; $H = 32
$codes = @(32..127) + @(160..255)
$bmp = New-Object System.Drawing.Bitmap ($W, $H)
$g = [System.Drawing.Graphics]::FromImage($bmp)
$g.TextRenderingHint = [System.Drawing.Text.TextRenderingHint]::AntiAliasGridFit
$font = New-Object System.Drawing.Font ("Consolas", 21, [System.Drawing.FontStyle]::Bold, [System.Drawing.GraphicsUnit]::Pixel)
$fmt = [System.Drawing.StringFormat]::GenericTypographic
$out = New-Object byte[] ($codes.Count * $W * $H)
$i = 0
foreach ($c in $codes) {
  $g.Clear([System.Drawing.Color]::Black)
  $s = [string][char]$c
  $sz = $g.MeasureString($s, $font, 100, $fmt)
  $x = [Math]::Floor(($W - $sz.Width) / 2)
  $g.DrawString($s, $font, [System.Drawing.Brushes]::White, $x, 4, $fmt)
  for ($y = 0; $y -lt $H; $y++) { for ($xx = 0; $xx -lt $W; $xx++) {
    $out[$i * $W * $H + $y * $W + $xx] = $bmp.GetPixel($xx, $y).G } }
  $i++
}
[System.IO.File]::WriteAllBytes((Join-Path $PSScriptRoot "font.bin"), $out)
Write-Output ("glifos " + $codes.Count + " bytes " + $out.Length)
