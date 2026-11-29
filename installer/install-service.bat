@echo off
REM Install OpenAVC as a Windows service using NSSM.
REM Run by the Inno Setup installer at every install and update (SetUpService
REM in setup.iss), which then puts back the variables an administrator set on
REM the previous service (KeepAdministratorEnvironment) and runs
REM start-service.bat.
REM
REM Arguments:
REM   %1 = Install directory (e.g., C:\Program Files\OpenAVC)
REM   %2 = Data directory (e.g., C:\ProgramData\OpenAVC)
REM
REM Exits 0 once the service is created and every setting below is written.
REM Otherwise it prints why, leaves no OpenAVC service of its own behind, and
REM exits with the step that failed, which setup.iss turns into what the
REM person is told (ServiceFailureMessage):
REM   2 = Windows was still removing the previous service
REM   3 = Windows did not create the service
REM   4 = a setting could not be written to it

set INSTALL_DIR=%~1
set DATA_DIR=%~2

REM Stop existing service if running
"%INSTALL_DIR%\nssm.exe" stop OpenAVC >nul 2>&1

REM Remove the previous service and create this one. Windows deletes a
REM removed service only once nothing holds it open (the Services window, or
REM Windows itself just after the service stopped), and until then creating
REM one of the same name fails with "marked for deletion". So this is tried
REM again, a second apart, for up to 30 seconds, until Windows answers that
REM no such service exists (sc's exit code 1060, the same in every language)
REM and then that the new one does. Each answer is Windows', never nssm's exit
REM code alone, which is 0 for some refusals.
set OPENAVC_TRIES=30
:openavc_install
set OPENAVC_FAILED=2
"%INSTALL_DIR%\nssm.exe" remove OpenAVC confirm >nul 2>&1
"%SystemRoot%\System32\sc.exe" query OpenAVC >nul 2>&1
if not errorlevel 1060 goto openavc_install_again
if errorlevel 1061 goto openavc_install_again
set OPENAVC_FAILED=3
"%INSTALL_DIR%\nssm.exe" install OpenAVC "%INSTALL_DIR%\openavc-server.exe"
if errorlevel 1 goto openavc_install_again
"%SystemRoot%\System32\sc.exe" query OpenAVC >nul 2>&1
if not errorlevel 1 goto openavc_installed
:openavc_install_again
set /a OPENAVC_TRIES-=1
if %OPENAVC_TRIES% LEQ 0 goto openavc_not_installed
ping -n 2 127.0.0.1 >nul 2>&1
goto openavc_install
:openavc_installed

REM Configure service parameters. A setting that could not be written would
REM leave a service that starts without it, so the service is removed again
REM (openavc_not_configured).
"%INSTALL_DIR%\nssm.exe" set OpenAVC DisplayName "OpenAVC Room Control Server"
if errorlevel 1 goto openavc_not_configured
"%INSTALL_DIR%\nssm.exe" set OpenAVC Description "Open-source AV room control platform"
if errorlevel 1 goto openavc_not_configured
"%INSTALL_DIR%\nssm.exe" set OpenAVC Start SERVICE_AUTO_START
if errorlevel 1 goto openavc_not_configured
"%INSTALL_DIR%\nssm.exe" set OpenAVC AppDirectory "%INSTALL_DIR%"
if errorlevel 1 goto openavc_not_configured

REM Set environment variables for the service.
REM OPENAVC_SERVICE_MANAGED=1 tells main.py that NSSM will relaunch us on
REM exit, so the cloud-restart path can just exit instead of also
REM spawning its own replacement (which would double-start under NSSM).
REM
REM The data, log and project paths and OPENAVC_SERVICE_MANAGED are the
REM installer's and are set to these values at every update.
REM OPENAVC_ALLOW_ANONYMOUS is a default: a value an administrator set on the
REM previous service replaces it, and any other variable they added is kept
REM (setup.iss). IsInstallerVariable in setup.iss names the installer's four;
REM keep the two in step.
REM
REM No OPENAVC_BIND: who can connect is Settings > Network > Accept
REM connections from, which is every network on an installed system until
REM someone changes it, and a value here would lock that setting. The
REM installer drops the 0.0.0.0 that earlier installers set here.
"%INSTALL_DIR%\nssm.exe" set OpenAVC AppEnvironmentExtra "OPENAVC_DATA_DIR=%DATA_DIR%" "OPENAVC_LOG_DIR=%DATA_DIR%\logs" "OPENAVC_PROJECT=%DATA_DIR%\projects\default\project.avc" "OPENAVC_ALLOW_ANONYMOUS=false" "OPENAVC_SERVICE_MANAGED=1"
if errorlevel 1 goto openavc_not_configured

REM Configure restart on failure
"%INSTALL_DIR%\nssm.exe" set OpenAVC AppExit Default Restart
if errorlevel 1 goto openavc_not_configured
"%INSTALL_DIR%\nssm.exe" set OpenAVC AppRestartDelay 5000
if errorlevel 1 goto openavc_not_configured

REM Exit code 42: an update or rollback is applied and the installer it
REM scheduled starts the version applied, so the service stays stopped
REM (LEAVE_STOPPED_EXIT_CODE in openavc\restart.py, which the server exits
REM with here). Every other code is started again, a failed start's retry
REM included.
"%INSTALL_DIR%\nssm.exe" set OpenAVC AppExit 42 Exit
if errorlevel 1 goto openavc_not_configured

REM A stop sends Ctrl+C, which the server handles, and gives its stop 20
REM seconds before NSSM ends the process: the server's whole stop fits in half
REM of it (SERVICE_STOP_SECONDS in openavc\core\stop_stages.py). Unset, NSSM
REM waited 1.5 seconds. Skip 6 leaves out the window and thread messages,
REM which reach nothing in the server, so the wait is the whole bound.
"%INSTALL_DIR%\nssm.exe" set OpenAVC AppStopMethodConsole 20000
if errorlevel 1 goto openavc_not_configured
"%INSTALL_DIR%\nssm.exe" set OpenAVC AppStopMethodSkip 6
if errorlevel 1 goto openavc_not_configured

REM Configure logging (NSSM's own stdout/stderr capture)
"%INSTALL_DIR%\nssm.exe" set OpenAVC AppStdout "%DATA_DIR%\logs\service-stdout.log"
if errorlevel 1 goto openavc_not_configured
"%INSTALL_DIR%\nssm.exe" set OpenAVC AppStderr "%DATA_DIR%\logs\service-stderr.log"
if errorlevel 1 goto openavc_not_configured
"%INSTALL_DIR%\nssm.exe" set OpenAVC AppStdoutCreationDisposition 4
if errorlevel 1 goto openavc_not_configured
"%INSTALL_DIR%\nssm.exe" set OpenAVC AppStderrCreationDisposition 4
if errorlevel 1 goto openavc_not_configured
"%INSTALL_DIR%\nssm.exe" set OpenAVC AppRotateFiles 1
if errorlevel 1 goto openavc_not_configured
"%INSTALL_DIR%\nssm.exe" set OpenAVC AppRotateBytes 52428800
if errorlevel 1 goto openavc_not_configured

REM Create data and log directories
if not exist "%DATA_DIR%" mkdir "%DATA_DIR%"
if not exist "%DATA_DIR%\logs" mkdir "%DATA_DIR%\logs"
if not exist "%DATA_DIR%\projects\default" mkdir "%DATA_DIR%\projects\default"
if not exist "%DATA_DIR%\backups" mkdir "%DATA_DIR%\backups"

REM The starter project is put in place by the server's first start, never
REM here: a reinstall over a system whose project file went missing must leave
REM the server to start the project's newest backup instead.

REM Restrict the data folder to the service and administrators, at every
REM install and update, so an update also fixes a system installed before
REM this step existed. Done while the service is stopped.
call "%INSTALL_DIR%\secure-data-dir.bat" "%DATA_DIR%"

echo OpenAVC service installed.
exit /b 0

:openavc_not_installed
if %OPENAVC_FAILED%==2 1>&2 echo The OpenAVC service was not installed: Windows was still removing the previous one.
if %OPENAVC_FAILED%==3 1>&2 echo The OpenAVC service was not installed: Windows did not create it.
exit /b %OPENAVC_FAILED%

:openavc_not_configured
"%INSTALL_DIR%\nssm.exe" remove OpenAVC confirm >nul 2>&1
1>&2 echo The OpenAVC service was not installed: a setting could not be written to it.
exit /b 4
