fn main() {
    // Exit quietly when the reader goes away (`hbridge catalog | head`), like
    // other Unix tools, instead of panicking on a broken pipe.
    unsafe {
        libc::signal(libc::SIGPIPE, libc::SIG_DFL);
    }
    let args: Vec<String> = std::env::args().skip(1).collect();
    std::process::exit(hbridge::cli::main(args));
}
