# Builds CropTrangPhuc.zip. Needs Python 3.14 (64-bit) on Windows. Keep the folder path short.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Set-Location $PSScriptRoot
$models = @(
  @('clothes.onnx', 'https://huggingface.co/Xenova/segformer_b2_clothes/resolve/main/onnx/model.onnx', '12AEE5578C95CD43706062D9A37E7359B320C147C92C437681C730A580716EF4'),
  @('face.onnx', 'https://huggingface.co/opencv/face_detection_yunet/resolve/main/face_detection_yunet_2023mar.onnx', '8F2383E4DD3CFBB4553EA8718107FC0423210DC964F9F4280604804ED2552FA4')
)
New-Item -ItemType Directory -Force model | Out-Null
foreach ($m in $models) {
  $f = "model\$($m[0])"
  if (-not (Test-Path $f)) { Invoke-WebRequest $m[1] -OutFile $f -UseBasicParsing }
  if ((Get-FileHash $f).Hash -ne $m[2]) { throw "Wrong checksum: $f" }
}
if (-not (Test-Path .venv)) { python -m venv .venv }
$py = '.venv\Scripts\python.exe'
& $py -m pip install -q --disable-pip-version-check --only-binary :all: -r requirements.txt
if ($LASTEXITCODE) { throw 'pip failed' }
& $py -m PyInstaller --noconfirm --log-level ERROR --windowed --onedir --name CropTrangPhuc --icon icon.ico --add-data 'model;model' --add-data 'icon.ico;.' --add-data 'THIRD_PARTY.md;.' app.py
if ($LASTEXITCODE) { throw 'PyInstaller failed' }
if (Test-Path CropTrangPhuc.zip) { Remove-Item CropTrangPhuc.zip }
Add-Type -AssemblyName System.IO.Compression.FileSystem
[IO.Compression.ZipFile]::CreateFromDirectory("$PSScriptRoot\dist\CropTrangPhuc", "$PSScriptRoot\CropTrangPhuc.zip", 'Optimal', $true)