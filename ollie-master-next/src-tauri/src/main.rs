// Launch as a GUI application in both debug and release builds.
#![cfg_attr(target_os = "windows", windows_subsystem = "windows")]

fn main() {
    ollie_master_next_lib::run()
}
