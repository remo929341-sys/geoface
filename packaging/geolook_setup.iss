; GeoLook Setup — Inno Setup 6 脚本（V1.2.2 方案 10 / 阶段7）
; 当前用户安装、不强制管理员、不装服务、不默认自启、卸载默认保留用户数据。
; 安装源为本证据目录下的 onedir 构建产物（staging 白名单后的构建结果），
; 绝不打包 work / .env / .jobs / tests / 开发机路径。

#define MyAppName "GeoLook"
#define MyAppVersion "1.2.2"
#define MyAppPublisher "GeoLook"
#define MyAppExeName "GeoLook.exe"
#define BuildRoot "D:\Program Files\spaces\2026_12_14_02-06-06\evidence\phase7\dist_ui"

[Setup]
AppId={{A7E3C1D4-9B62-4F0A-8D31-6E5F2A0C7B94}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={userappdata}\{#MyAppName}
DefaultGroupName={#MyAppName}
; 当前用户安装，不要求管理员；不安装 Windows 服务；不添加开机自启。
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=commandline
OutputDir=D:\Program Files\spaces\2026_12_14_02-06-06\evidence\phase7\setup_out_ui
OutputBaseFilename=GeoLook_Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
Uninstallable=yes
; 卸载默认只删程序文件；用户数据（Workspace/Config/SecretStore/日志/任务历史）在安装目录之外，不受影响。
UninstallLogMode=append
DisableProgramGroupPage=yes
LicenseFile=D:\geolook-main\LICENSE

[Languages]
; 仅用 Inno Setup 官方自带语言；应用 GUI 的 zh/en/ja 三语由 ThemeManager 提供，
; 与安装器语言无关。官方 6.7.3 不含 ChineseSimplified.isl，故不虚构第三方语言文件。
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "japanese"; MessagesFile: "compiler:Languages\Japanese.isl"

[Tasks]
Name: "desktopicon"; Description: "Create desktop shortcut"; GroupDescription: "Additional icons:"
; 明确不提供任何"开机启动"任务（方案 10.2：不默认开机自启）。

[Files]
; 主程序 onedir（GeoLook.exe + _internal 全部运行资源/二进制/只读 Schema）
Source: "{#BuildRoot}\geolook\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; Worker onedir（geolook_worker.exe + _internal，供 frozen CLI 任务调度）
Source: "{#BuildRoot}\geolook_worker\*"; DestDir: "{app}\worker"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
; 不默认启动、不注册服务、不写注册表自启项。

[UninstallDelete]
; 仅删除安装目录内的运行时锁/临时痕迹；用户数据目录不在 {app} 内，不会被删。
Type: filesandordirs; Name: "{app}\runtime"
