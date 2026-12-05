; 视频下载器 Inno Setup 安装脚本
; 编译：ISCC.exe VideoDownloader.iss
; 前置：项目根目录执行 pyinstaller --noconfirm --clean VideoDownloader.spec
#define MyAppName "视频下载器"
#define MyAppVersion "2.0.0"
#define MyAppPublisher "Liu Youliang"
#define MyAppExeName "VideoDownloader.exe"
#define ProjectRoot ".."

[Setup]
AppId={{6B6CFF5B-38C6-4B0F-A2B3-8C6B0FF5B6C4}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\Programs\VideoDownloader
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=.
OutputBaseFilename=VideoDownloader_Setup_v{#MyAppVersion}
SetupIconFile={#ProjectRoot}\assets\VideoDownloader.ico
UninstallDisplayName={#MyAppName}
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=zip
SolidCompression=no
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#ProjectRoot}\dist\VideoDownloader\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#ProjectRoot}\README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#ProjectRoot}\LICENSE"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#MyAppName}}"; Flags: nowait postinstall skipifsilent

[Messages]
SetupAppTitle=安装
SetupWindowTitle=安装 - %1
UninstallAppTitle=卸载
UninstallAppFullTitle=%1 卸载
InformationTitle=信息
ConfirmTitle=确认
ErrorTitle=错误
SetupLdrStartupMessage=现在将安装 %1。想要继续吗？
ButtonBack=< 上一步(&B)
ButtonNext=下一步(&N) >
ButtonInstall=安装(&I)
ButtonOK=确定
ButtonCancel=取消
ButtonYes=是(&Y)
ButtonNo=否(&N)
ButtonFinish=完成(&F)
ButtonBrowse=浏览(&B)...
WelcomeLabel1=欢迎使用 [name] 安装向导
WelcomeLabel2=现在将安装 [name/ver] 到您的电脑中。%n%n推荐您先关闭所有其他应用程序。
SelectDirDesc=您想将 [name] 安装在哪里？
SelectDirLabel3=Setup 将安装 [name] 到下列文件夹中。
SelectDirBrowseLabel=点击“下一步”继续。如果您想选择其它文件夹，点击“浏览”。
DiskSpaceMBLabel=程序至少需要 [mb] MB 的磁盘空间。
ReadyLabel1=准备安装
ReadyLabel2a=点击“安装”继续此安装程序。
FinishedHeadingLabel=[name] 安装完成
FinishedLabel=Setup 已在您的电脑中安装了 [name]。此应用程序可以通过安装的快捷方式运行。
ClickFinish=点击“完成”退出安装程序。
UninstallStatusLabel=正在从您的计算机卸载 %1...
StatusExtractFiles=正在提取文件...
StatusCreateDirs=正在创建目录...
StatusCreateIcons=正在创建快捷方式...

[CustomMessages]
CreateDesktopIcon=创建桌面快捷方式(&D)
AdditionalIcons=附加图标：
LaunchProgram=运行 %1
