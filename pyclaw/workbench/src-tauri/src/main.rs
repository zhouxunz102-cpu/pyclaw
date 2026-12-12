#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]
use tauri::{WebviewUrl,WebviewWindowBuilder,Url};
// 仅打开启动器创建的本地服务，阻止外部页面接管工作台。
fn main() {
 tauri::Builder::default().setup(|app| {
 let url=Url::parse(&std::env::var("PYCLAW_UI_URL")?)?;
 assert!(url.scheme()=="http" && url.host_str()==Some("127.0.0.1"));
 let origin=url.origin();
 WebviewWindowBuilder::new(app,"main",WebviewUrl::External(url))
 .data_directory(std::path::PathBuf::from(std::env::var("PYCLAW_WEBVIEW_DIR")?))
 .title("PyClaw 工作台").inner_size(1280.,840.).min_inner_size(900.,640.)
 .disable_drag_drop_handler().on_navigation(move |to| to.origin()==origin).build()?;
 Ok(())
 }).run(tauri::generate_context!()).expect("无法启动工作台");
}
