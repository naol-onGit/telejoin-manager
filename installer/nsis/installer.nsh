; TeleJoin Manager custom NSIS additions.
;
; The assisted installer asks whether to create a desktop shortcut after the
; installation directory page. The Start Menu shortcut is always created.
; Silent installs (/S) skip the page and keep the default (create shortcut).

!include "nsDialogs.nsh"

!ifndef BUILD_UNINSTALLER
Var DesktopShortcutCheckbox
Var DesktopShortcutState
!endif

; Default to creating the desktop shortcut so silent installs keep it.
!macro customInit
  StrCpy $DesktopShortcutState ${BST_CHECKED}
!macroend

; Expanded after MUI2.nsh is included, so MUI_HEADER_TEXT is available.
!macro customPageAfterChangeDir
  Function DesktopShortcutPage
    !insertmacro MUI_HEADER_TEXT "Choose Installation Options" "Select whether to create a desktop shortcut."
    nsDialogs::Create 1018
    Pop $0
    ${If} $0 == error
      Abort
    ${EndIf}
    ${NSD_CreateCheckbox} 0 0 100% 12u "Create a desktop shortcut for TeleJoin Manager"
    Pop $DesktopShortcutCheckbox
    ${NSD_Check} $DesktopShortcutCheckbox
    nsDialogs::Show
  FunctionEnd

  Function DesktopShortcutPageLeave
    ${NSD_GetState} $DesktopShortcutCheckbox $DesktopShortcutState
  FunctionEnd

  Page custom DesktopShortcutPage DesktopShortcutPageLeave
!macroend

!macro customInstall
  ${If} $DesktopShortcutState == ${BST_UNCHECKED}
    Delete "$newDesktopLink"
  ${EndIf}
!macroend
