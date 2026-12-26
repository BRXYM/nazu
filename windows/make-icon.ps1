param([Parameter(Mandatory)][string] $OutputPath)

Add-Type -AssemblyName System.Drawing
$sizes = 16, 24, 32, 48, 64, 128, 256
$images = foreach ($size in $sizes) {
    $art = [Drawing.Bitmap]::new($size, $size)
    $drawing = [Drawing.Graphics]::FromImage($art)
    $drawing.SmoothingMode = [Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $drawing.ScaleTransform($size / 256.0, $size / 256.0)
    $background = [Drawing.SolidBrush]::new([Drawing.Color]::FromArgb(94, 80, 217))
    $accent = [Drawing.Pen]::new([Drawing.Color]::White, 23)
    $accent.StartCap = $accent.EndCap = [Drawing.Drawing2D.LineCap]::Round
    $shape = [Drawing.Drawing2D.GraphicsPath]::new()
    $shape.AddArc(6, 6, 88, 88, 180, 90)
    $shape.AddArc(162, 6, 88, 88, 270, 90)
    $shape.AddArc(162, 162, 88, 88, 0, 90)
    $shape.AddArc(6, 162, 88, 88, 90, 90)
    $shape.CloseFigure()
    $drawing.FillPath($background, $shape)
    $accent.Color = [Drawing.Color]::FromArgb(129, 239, 216)
    $drawing.DrawBezier($accent, 48, 158, 100, 257, 152, 31, 208, 127)
    $accent.Color = [Drawing.Color]::White
    $drawing.DrawBezier($accent, 48, 132, 124, -30, 128, 270, 208, 104)
    if ($size -eq 256) {
        $art.Save((Join-Path $PSScriptRoot '..\ui\public\assets\mark.png'), [Drawing.Imaging.ImageFormat]::Png)
    }
    $buffer = [IO.MemoryStream]::new()
    $art.Save($buffer, [Drawing.Imaging.ImageFormat]::Png)
    ,$buffer.ToArray()
    $buffer.Dispose()
    $shape.Dispose()
    $accent.Dispose()
    $background.Dispose()
    $drawing.Dispose()
    $art.Dispose()
}

$stream = [IO.BinaryWriter]::new([IO.File]::Create($OutputPath))
try {
    $stream.Write([uint16] 0)
    $stream.Write([uint16] 1)
    $stream.Write([uint16] $images.Count)
    $offset = 6 + 16 * $images.Count
    for ($index = 0; $index -lt $images.Count; $index++) {
        $sizeByte = [byte] ($sizes[$index] % 256)
        $stream.Write($sizeByte)
        $stream.Write($sizeByte)
        $stream.Write([uint16] 0)
        $stream.Write([uint16] 1)
        $stream.Write([uint16] 32)
        $stream.Write([uint32] $images[$index].Length)
        $stream.Write([uint32] $offset)
        $offset += $images[$index].Length
    }
    foreach ($png in $images) { $stream.Write([byte[]] $png) }
}
finally { $stream.Dispose() }
