# Builds T:\unreal\metahuman\hair\tools\hair_abc_write.exe from hair_abc_write.cpp with the MSVC build tools and the
# Alembic / Imath libraries that ship with Unreal 5.8 (no Unreal process is started).
#   powershell -ExecutionPolicy Bypass -File tools/unreal/metahuman/hair_abc_build.ps1
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$tp = "C:\Users\Kiha Ahn\Epic Games\UE_5.8\Engine\Source\ThirdParty"
$abc = Get-ChildItem "$tp\Alembic\Deploy" -Directory | Select-Object -First 1
$imath = Get-ChildItem "$tp\Imath\Deploy" -Directory | Select-Object -First 1
$out = "T:\unreal\metahuman\hair\tools"
New-Item -ItemType Directory -Force $out | Out-Null
$vs = & "C:\Program Files (x86)\Microsoft Visual Studio\Installer\vswhere.exe" -all -products * -property installationPath | Select-Object -First 1
$imathLib = (Get-ChildItem "$($imath.FullName)\VS2015\x64\lib\Imath*.lib" | Where-Object { $_.Name -notmatch "_d\.lib$" } | Select-Object -First 1).FullName
$cmd = "`"$vs\VC\Auxiliary\Build\vcvars64.bat`" >nul && cl /nologo /O2 /MD /EHsc /std:c++17 /DNOMINMAX /I`"$($abc.FullName)\include`" /I`"$($imath.FullName)\include`" /I`"$($imath.FullName)\include\Imath`" `"$here\hair_abc_write.cpp`" /Fo`"$out\\`" /Fe`"$out\hair_abc_write.exe`" /link `"$($abc.FullName)\VS2015\x64\lib\Alembic.lib`" `"$imathLib`""
cmd /c $cmd
if ($LASTEXITCODE -ne 0) { throw "build failed" }
Write-Output "built $out\hair_abc_write.exe"
