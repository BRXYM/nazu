Unicode true
!include MUI2.nsh

!define PRODUCT "Sumi"
!define UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\Sumi"
!define LEGACY_UNINSTALL_KEY_NAZU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Nazu"
!define LEGACY_UNINSTALL_KEY_DAIZOU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Daizou"
!define LEGACY_UNINSTALL_KEY_BIU "Software\Microsoft\Windows\CurrentVersion\Uninstall\CloudMusicBiu"

Name "${PRODUCT}"
OutFile "${PACKAGE_OUT}"
InstallDir "$LOCALAPPDATA\Programs\Sumi"
InstallDirRegKey HKCU "${UNINSTALL_KEY}" "InstallLocation"
RequestExecutionLevel user
SetCompressor /SOLID zlib
VIProductVersion "${VERSION}.0"
VIAddVersionKey /LANG=2052 "ProductName" "${PRODUCT}"
VIAddVersionKey /LANG=2052 "FileDescription" "${PRODUCT} 安装程序"
VIAddVersionKey /LANG=2052 "FileVersion" "${VERSION}"

!define MUI_ICON "${APP_FILES}\runtime\app.ico"
!define MUI_UNICON "${APP_FILES}\runtime\app.ico"
!define MUI_FINISHPAGE_RUN "$INSTDIR\Sumi.exe"
!define MUI_FINISHPAGE_RUN_TEXT "启动 Sumi"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "SimpChinese"

!macro RequireClosed prefix
Function ${prefix}.onInit
  System::Call 'kernel32::OpenMutexW(i 0x100000, i 0, w "Local\SumiPackaged") p .r0'
  StrCmp $0 0 check_nazu
  System::Call 'kernel32::CloseHandle(p r0)'
  Goto blocked
  check_nazu:
  System::Call 'kernel32::OpenMutexW(i 0x100000, i 0, w "Local\NazuPackaged") p .r0'
  StrCmp $0 0 check_daizou
  System::Call 'kernel32::CloseHandle(p r0)'
  Goto blocked
  check_daizou:
  System::Call 'kernel32::OpenMutexW(i 0x100000, i 0, w "Local\DaizouPackaged") p .r0'
  StrCmp $0 0 check_cloudmusic
  System::Call 'kernel32::CloseHandle(p r0)'
  Goto blocked
  check_cloudmusic:
  System::Call 'kernel32::OpenMutexW(i 0x100000, i 0, w "Local\CloudMusicBiuPackaged") p .r0'
  StrCmp $0 0 closed
  System::Call 'kernel32::CloseHandle(p r0)'
  blocked:
  MessageBox MB_OK|MB_ICONEXCLAMATION "请先关闭正在运行的播放器。" /SD IDOK
  SetErrorLevel 2
  Abort
  closed:
FunctionEnd
!macroend

!insertmacro RequireClosed ""
!insertmacro RequireClosed "un"

Section "安装"
  SetShellVarContext current
  SetOutPath "$INSTDIR"
  File /r "${APP_FILES}\*"
  IfFileExists "$INSTDIR\runtime\biu\resources\app\.electron\main.mjs" 0 +2
  RMDir /r "$INSTDIR\runtime\biu"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  DeleteRegKey HKCU "${LEGACY_UNINSTALL_KEY_NAZU}"
  DeleteRegKey HKCU "${LEGACY_UNINSTALL_KEY_DAIZOU}"
  DeleteRegKey HKCU "${LEGACY_UNINSTALL_KEY_BIU}"
  Delete "$SMPROGRAMS\Nazu.lnk"
  Delete "$SMPROGRAMS\代奏.lnk"
  Delete "$SMPROGRAMS\叠音.lnk"
  Delete "$SMPROGRAMS\网易云 × Biu.lnk"
  Delete "$SMPROGRAMS\自选歌单.lnk"
  RMDir /r "$LOCALAPPDATA\Programs\Nazu"
  RMDir /r "$LOCALAPPDATA\Programs\Daizou"
  RMDir /r "$LOCALAPPDATA\Programs\CloudMusicBiu"
  Delete "$INSTDIR\Nazu.exe"
  Delete "$INSTDIR\Daizou.exe"
  Delete "$INSTDIR\CloudMusicBiu.exe"
  Delete "$INSTDIR\Dieyin.exe"
  CreateShortcut "$SMPROGRAMS\Sumi.lnk" "$INSTDIR\Sumi.exe"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayName" "${PRODUCT}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayIcon" "$INSTDIR\Sumi.exe"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoRepair" 1
SectionEnd

Section "Uninstall"
  SetShellVarContext current
  SetOutPath "$LOCALAPPDATA"
  Delete "$SMPROGRAMS\Sumi.lnk"
  DeleteRegKey HKCU "${UNINSTALL_KEY}"
  Delete "$INSTDIR\Sumi.exe"
  Delete "$INSTDIR\README.md"
  Delete "$INSTDIR\LICENSE-Biu.md"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir /r "$INSTDIR\_internal"
  RMDir /r "$INSTDIR\runtime"
  RMDir "$INSTDIR"
SectionEnd
