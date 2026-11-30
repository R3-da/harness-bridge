fn main() {
    // Exit quietly when the reader goes away (`hbridge catalog | head`), like
    // other Unix tools, instead of panicking on a broken pipe.
    hbridge::sys::default_sigpipe();
    let args: Vec<String> = std::env::args().skip(1).collect();
    std::process::exit(hbridge::cli::main(args));
}
