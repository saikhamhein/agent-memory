use agent_memory_server::{api, config::Config, replay, store::Store};
use clap::{Parser, Subcommand};
use std::path::PathBuf;

mod migrate;

#[derive(Parser)]
#[command(version, about = "Shared agent memory HTTP service")]
struct Cli {
    #[command(subcommand)]
    command: Command,
}
#[derive(Subcommand)]
enum Command {
    /// Compare explicit JSON memory snapshots offline; never opens a database.
    Replay {
        #[arg(long)]
        suite: PathBuf,
        #[arg(long)]
        baseline: PathBuf,
        #[arg(long)]
        candidate: PathBuf,
        /// Freeze expiry decisions for reproducible experiments (YYYY-MM-DD).
        #[arg(long)]
        as_of: String,
    },
    /// Serve an existing store; missing databases fail rather than silently starting empty.
    Serve {
        #[arg(long)]
        config: PathBuf,
    },
    /// Explicitly initialize an empty v2 store.
    Init {
        #[arg(long)]
        database: PathBuf,
    },
    /// Migrate a v1 store to v2 in one transaction. Run it with the service stopped.
    Migrate {
        #[arg(long)]
        database: PathBuf,
        /// Print the report and roll back.
        #[arg(long)]
        dry_run: bool,
        /// Pin this slug's memory (repeatable).
        #[arg(long = "pin", value_name = "SLUG")]
        pins: Vec<String>,
    },
    /// Make a consistent SQLite backup. Refuses to overwrite the output.
    Backup {
        #[arg(long)]
        database: PathBuf,
        #[arg(long)]
        output: PathBuf,
    },
    /// Validate configuration and database access without listening.
    Check {
        #[arg(long)]
        config: PathBuf,
    },
}

#[tokio::main]
async fn main() -> anyhow::Result<()> {
    match Cli::parse().command {
        Command::Replay {
            suite,
            baseline,
            candidate,
            as_of,
        } => {
            let suite = replay::Suite::load(&suite)?;
            let read = |path: &std::path::Path| -> anyhow::Result<Vec<replay::Entry>> {
                Ok(serde_json::from_str(&replay::read_bounded(
                    path,
                    replay::MAX_SNAPSHOT_BYTES,
                )?)?)
            };
            let date = chrono::NaiveDate::parse_from_str(&as_of, "%Y-%m-%d")?;
            anyhow::ensure!(date.to_string() == as_of, "as_of must use YYYY-MM-DD");
            let report = replay::compare(&suite, &read(&baseline)?, &read(&candidate)?, date)?;
            println!("{}", serde_json::to_string_pretty(&report)?);
            if report["passed"] != true {
                std::process::exit(2);
            }
        }
        Command::Init { database } => {
            Store::init(&database)?;
            println!("Store initialized");
        }
        Command::Migrate {
            database,
            dry_run,
            pins,
        } => {
            let report =
                migrate::migrate(&database, &database.with_file_name("mnt"), &pins, dry_run)?;
            println!("{}", serde_json::to_string_pretty(&report)?);
        }
        Command::Backup { database, output } => {
            Store::backup(&database, &output)?;
            println!("Backup complete: {}", output.display());
        }
        Command::Check { config } => {
            let config = Config::load(&config)?;
            let store = Store::open(&config.database, &config.mount_dir())?;
            println!("{}", store.status()?);
        }
        Command::Serve { config } => {
            let config = Config::load(&config)?;
            let store = Store::open(&config.database, &config.mount_dir())?;
            let listener = tokio::net::TcpListener::bind(config.listen).await?;
            eprintln!(
                "agent-memory-server {} listening on {}",
                env!("CARGO_PKG_VERSION"),
                listener.local_addr()?
            );
            let mut terminate =
                tokio::signal::unix::signal(tokio::signal::unix::SignalKind::terminate())?;
            let shutdown = async move {
                tokio::select! { _ = tokio::signal::ctrl_c() => (), _ = terminate.recv() => () }
                eprintln!("Shutdown requested; draining requests");
            };
            let server =
                axum::serve(listener, api::router(config, store)).with_graceful_shutdown(shutdown);
            // systemd supplies the final stop timeout if an external DB lock persists.
            server.await?;
        }
    }
    Ok(())
}
