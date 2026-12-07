@echo off
rem EgoDesk -> board (192.168.10.2). Double-click. You type the board passwords yourself.
rem Copies the WHOLE program (every ego\*.py, apps\*.py, egodesk.py, every file in web\) and checks each one
rem on the board against board_md5.txt. (Up to v3.7.8 only a fixed list was copied, so a new or changed
rem file outside that list - db.py in v3.7.8 - was left old on the board. v3.7.29: apps\ too - video.py.)
cd /d "%~dp0"
set B=ego@192.168.10.2
set T=/tmp/egodesk_up

echo.
echo === Check: is this version already on the board?  (type the ego password) ===
ssh %B% "rm -rf %T% && mkdir -p %T% && md5sum -c --quiet /dev/stdin" < board_md5.txt
if %errorlevel%==0 (
  echo.
  echo All files already match - nothing to copy.
  echo If the browser still shows the old page, press Ctrl+F5.
  pause
  exit /b 0
)

echo.
echo === [1/2] Copy the files to the board  (type the ego password) ===
scp -r ego apps web egodesk.py board_md5.txt %B%:%T%/ || goto fail

echo.
echo === [2/2] Install to /opt/egodesk and restart EgoDesk  (ego password, then sudo password) ===
ssh -t %B% "sudo cp %T%/ego/*.py /opt/egodesk/ego/ && sudo cp %T%/apps/*.py /opt/egodesk/apps/ && sudo cp %T%/egodesk.py /opt/egodesk/ && sudo cp %T%/web/* /opt/egodesk/web/ && md5sum -c --quiet %T%/board_md5.txt && echo ALL FILES OK && sudo systemctl restart egodesk && sleep 3 && systemctl is-active egodesk" || goto fail

echo.
echo DONE: all files OK and EgoDesk is active.
echo In the browser press Ctrl+F5, then check the version on the System page.
pause
exit /b 0

:fail
echo.
echo FAILED - please send a screenshot of this window.
pause
exit /b 1
