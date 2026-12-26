# Prepara el entorno aislado que ejecuta las pruebas de los repositorios: una distribucion de WSL propia, en D:, sin acceso a los discos.
# No cambia tu distribucion predeterminada ni tu .wslconfig. -Quitar la borra con todo su contenido.
param([switch]$Quitar)
. "$PSScriptRoot\entorno.ps1"
$env:WSL_UTF8 = 1
$Nombre = 'codeintel-sandbox'
$Carpeta = "$Raiz\sandbox"
$Imagen = "$Carpeta\descarga\ubuntu.wsl"
if (-not (Get-Command wsl -ErrorAction SilentlyContinue)) { throw 'Este equipo no tiene WSL. Instalalo con: wsl --install --no-distribution' }
$Existe = (wsl -l -q) -contains $Nombre

if ($Quitar) {
    if ($Existe) { wsl --unregister $Nombre; Test-Exit 'Quitar la distribucion' }
    Remove-Item "$Carpeta\estado.json" -ErrorAction SilentlyContinue
    'Entorno aislado eliminado.'
    return
}
if (-not $Existe) {
    New-Item -ItemType Directory -Force "$Carpeta\descarga", "$Carpeta\distro" | Out-Null
    $Catalogo = Invoke-RestMethod 'https://raw.githubusercontent.com/microsoft/WSL/master/distributions/DistributionInfo.json'
    $Ubuntu = ($Catalogo.ModernDistributions.Ubuntu | Where-Object Name -eq 'Ubuntu-24.04').Amd64Url
    if (-not $Ubuntu) { throw 'El catalogo de WSL no ofrece Ubuntu-24.04.' }
    $Huella = $Ubuntu.Sha256 -replace '^0x', ''
    if (-not (Test-Path $Imagen) -or (Get-FileHash $Imagen).Hash -ne $Huella) {
        'Descargando Ubuntu 24.04 (unos 390 MB)'
        curl.exe -fL --retry 3 -o $Imagen $Ubuntu.Url; Test-Exit 'Descargar la imagen'
        if ((Get-FileHash $Imagen).Hash -ne $Huella) { Remove-Item $Imagen; throw 'La imagen descargada no coincide con su huella oficial.' }
    }
    'Creando la distribucion en D:'
    wsl --import $Nombre "$Carpeta\distro" $Imagen --version 2; Test-Exit 'Importar la distribucion'
    Remove-Item $Imagen
}
'Instalando lo necesario dentro del entorno (tarda varios minutos en un disco USB)'
cmd /c "wsl -d $Nombre -u root --cd / --exec bash -s < `"$Raiz\backend\codeintel\sandbox\provision.sh`""; Test-Exit 'Preparar el entorno'
wsl --terminate $Nombre | Out-Null
'Comprobando el aislamiento'
Push-Location "$Raiz\backend"
try { & $Python -X utf8 -m codeintel.services.execution; Test-Exit 'Comprobar el aislamiento' } finally { Pop-Location }
