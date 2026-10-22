@echo off
rem Engram desktop launcher - beta path.
rem
rem The generated apphost (Engram.exe) does not reach managed Main on this
rem machine: it starts, stays alive, writes nothing to stderr and never runs
rem Program.Main (verified by the missing %TEMP%\engram-app.log). Running the
rem dll through the dotnet host works, so that is the supported start path until
rem the apphost is fixed.
setlocal
set "REPO=%~dp0.."
pushd "%REPO%"
if exist "%REPO%\app\publish-fd\Engram.dll" (
    dotnet "%REPO%\app\publish-fd\Engram.dll" %*
) else (
    dotnet "%REPO%\app\bin\Debug\net10.0\Engram.dll" %*
)
popd
endlocal
