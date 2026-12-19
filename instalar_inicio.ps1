# Instala/actualiza Jarvis, crea el icono "Jarvis" del escritorio y lo abre.
# Ya no arranca con Windows. Quitarlo todo: .\instalar_inicio.ps1 -Quitar
param([switch] $Quitar, [switch] $NoAbrir)
$ErrorActionPreference = 'Stop'

$dir     = Split-Path -Parent $MyInvocation.MyCommand.Path   # carpeta de Jarvis (~\Jarvis)
$venv    = "$dir\.venv"
$py      = "$venv\Scripts\python.exe"
$pyw     = "$venv\Scripts\pythonw.exe"
$script  = "$dir\clap_wake.py"
$startup = [Environment]::GetFolderPath('Startup')
$lnkPath = Join-Path $startup 'Jarvis (doble aplauso).lnk'
$hudLnk  = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Jarvis HUD.lnk'
$appLnk  = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Jarvis.lnk'

# Detiene cualquier instancia en marcha
Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" |
    Where-Object { $_.CommandLine -and $_.CommandLine.IndexOf($script, [StringComparison]::OrdinalIgnoreCase) -ge 0 } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force }

if ($Quitar) {
    Remove-Item $lnkPath, $hudLnk, $appLnk -ErrorAction SilentlyContinue
    Write-Host 'Jarvis detenido y sin accesos directos.' -ForegroundColor Yellow
    return
}

# Entorno de Python propio (no depende de ningun otro proyecto)
if (-not (Test-Path $py)) {
    Write-Host 'Creando el entorno de Python de Jarvis...'
    & uv venv --quiet --python 3.13 $venv
    if ($LASTEXITCODE) { throw 'No se pudo crear el entorno de Python 3.13.' }
}
& uv pip install --quiet --python $py -r "$dir\requirements.txt" -c "$dir\requirements.lock"
if ($LASTEXITCODE) { throw 'No se pudieron instalar las dependencias de Python.' }

# Interfaz grafica (React): se compila si aun no existe
if (-not (Test-Path "$dir\ui\dist\index.html")) {
    Push-Location "$dir\ui"
    try {
        npm.cmd ci --no-audit --no-fund
        if ($LASTEXITCODE) { throw 'No se pudieron instalar las dependencias de la interfaz.' }
        npm.cmd run build
        if ($LASTEXITCODE) { throw 'No se pudo compilar la interfaz.' }
    } finally {
        Pop-Location
    }
}

$ws = New-Object -ComObject WScript.Shell

# Ya no arranca con Windows: se quita el acceso de la carpeta Inicio y el viejo "Jarvis HUD"
Remove-Item $lnkPath, $hudLnk -ErrorAction SilentlyContinue

# Icono "Jarvis" en el escritorio: arranca Jarvis y abre su interfaz (apagado hasta pulsar Iniciar)
$app = $ws.CreateShortcut($appLnk)
$app.TargetPath       = $pyw
$app.Arguments        = "`"$script`""
$app.WorkingDirectory = $dir
$app.Description      = 'Jarvis: abre la interfaz; pulse Iniciar para que le escuche'
$app.Save()

if (-not $NoAbrir) {
    Start-Process $pyw -ArgumentList "`"$script`"" -WorkingDirectory $dir
}
Write-Host "Jarvis instalado. Ya no arranca con Windows." -ForegroundColor Green
Write-Host "Abralo con el icono 'Jarvis' del escritorio y pulse Iniciar en la interfaz."
Write-Host "Log: $dir\clap_wake.log"
