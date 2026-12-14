@echo off

REM ==============================================================================
REM EXPECTED ARGUMENTS:
REM   %1 = PYTHON_VERSION_ENV      (e.g. 3.12)
REM   %2 = DAI_VERSION             (e.g. 3.2.0)
REM   %3 = DAI_NODES_VERSION       (e.g. 0.3.6)
REM   %4 = PLATFORM                (e.g. rvc4)
REM   %5 = DEVICE_PASSWORD         ("" allowed)
REM   %6 = LOCAL_STATIC_REGISTRY   ("" allowed)
REM   %7 = ROOT_DIR                (e.g. .)
REM   %8 = LOG_LEVEL               (e.g. INFO)
REM ==============================================================================

if "%4"=="" (
    echo Usage:
    echo   run_tests_standalone.cmd PYTHON_VERSION_ENV DAI_VERSION DAI_NODES_VERSION PLATFORM DEVICE_PASSWORD LOCAL_STATIC_REGISTRY ROOT_DIR LOG_LEVEL
    exit /b 1
)

set PYTHON_VERSION_ENV=%1
set PLATFORM=%2
set DEVICE_PASSWORD=%3
set LOCAL_STATIC_REGISTRY=%4
set ROOT_DIR=%5
set LOG_LEVEL=%6
set DAI_VERSION=%7
set DAI_NODES_VERSION=%8

echo ==========================================
echo Running standalone tests with:
echo   PYTHON_VERSION_ENV = %PYTHON_VERSION_ENV%
echo   PLATFORM            = %PLATFORM%
echo   DEVICE_PASSWORD     = %DEVICE_PASSWORD%
echo   LOCAL_STATIC_REG    = %LOCAL_STATIC_REGISTRY%
echo   ROOT_DIR            = %ROOT_DIR%
echo   LOG_LEVEL           = %LOG_LEVEL%
echo   DAI_VERSION         = %DAI_VERSION%
echo   DAI_NODES_VERSION   = %DAI_NODES_VERSION%
echo ==========================================

REM ==============================================================================
REM A requested version is required. Updating to latest is best-effort.
REM ==============================================================================

where oakctl >nul 2>&1
if not errorlevel 1 (
    if not "%EXTERNALLY_MANAGED_OAK_ARTIFACTS%"=="true" (
        if defined OAKCTL_VERSION (
            echo Installing oakctl %OAKCTL_VERSION%...
            oakctl self-update --version "%OAKCTL_VERSION%" --skip-usbd
            if errorlevel 1 exit /b 1
        ) else (
            echo Updating oakctl to the latest release...
            oakctl self-update --skip-usbd
            if errorlevel 1 echo Warning: oakctl update failed, continuing with the installed version.
        )
    )
    echo Testing with oakctl version:
    oakctl version
    if errorlevel 1 echo Could not determine oakctl version.
) else (
    if not "%EXTERNALLY_MANAGED_OAK_ARTIFACTS%"=="true" if defined OAKCTL_VERSION (
        echo oakctl not found, cannot install %OAKCTL_VERSION%.
        exit /b 1
    )
    echo oakctl not found, skipping self-update.
)

echo Creating virtual environment...
py -%PYTHON_VERSION_ENV% -m venv .venv

if errorlevel 1 (
    echo Failed to create virtual environment
    exit /b 1
)

REM Activate venv
call .venv\Scripts\activate.bat

pip install -r tests/requirements.txt

adb root 

REM ==============================================================================
REM Run tests
REM ==============================================================================

echo Running tests...

pytest -v -r a --log-cli-level=%LOG_LEVEL% --log-file=out.log --color=yes ^
    --depthai-version=%DAI_VERSION% ^
    --depthai-nodes-version=%DAI_NODES_VERSION% ^
    --environment-variables=DEPTHAI_PLATFORM=%PLATFORM% ^
    --platform=%PLATFORM% ^
    --python-version=%PYTHON_VERSION_ENV% ^
    --device-password=%DEVICE_PASSWORD% ^
    --local-static-registry=%LOCAL_STATIC_REGISTRY% ^
    --root-dir "%ROOT_DIR%" ^
    -q "%~dp0test_examples_standalone.py"
