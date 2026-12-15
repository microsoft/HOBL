# HoblZoomBots release

## Repository checkout

The Git repository excludes `media/recorded_video.i420` and
`runtime/libmeetingsdk.so` because they exceed GitHub's regular file-size limit.
Existing local copies are kept, but fresh clones do not include these files.
Restore both files from an approved internal copy to their original paths before
building or running the bots. A download/storage approach has not yet been set
up. The complete release-bundle instructions below assume both files are present.

## Requirements

- Windows PowerShell 5.1+ and Docker Desktop running Linux x86-64 containers.
- An authorized Zoom meeting and Zoom **Meeting SDK** client key and secret.
  OAuth-only credentials are not a substitute.
- Internet access for Zoom and the first runtime image build.

Extract the entire ZIP into a writable folder. Open PowerShell in the extracted
`hoblzoom-release` folder. No compiler, Python installation, separate SDK download,
or `.env` / `.env.example` file is needed. The package includes the prebuilt Release bot
in `runtime`, SDK libraries, and prerecorded audio/video. The first start builds
only the Docker runtime image; it does not compile the bot.

## Bundle layout

```text
hoblzoom-release/
  start-bots.ps1
  stop-bots.ps1
  README.md
  package-info.json
  checksums.json
  .dockerignore
  config/
    compose.yml
  tools/
    connection-string.psm1
  container/
    Dockerfile
    entrypoint.sh
  runtime/
    zoom_linux_bot
    ...Zoom SDK and Qt runtime files
  media/
    recorded_audio.wav
    recorded_video.i420
```

Only the launchers and instructions are at the top level, along with integrity
metadata and the Docker build-context allowlist. Container startup/JWT code,
Compose configuration, and credential helpers have separate folders. JWT
generation is embedded directly in `container/entrypoint.sh`; there is no
separate Python helper file. Python runs inside Docker, not on the host. Keep the
bundle intact; capacity-test scripts and their dotenv templates are not included.

## Start bots

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\start-bots.ps1 `
  -ClientKey '<MEETING_SDK_CLIENT_KEY>' `
  -ClientSecret '<MEETING_SDK_CLIENT_SECRET>' `
  -MeetingId '12345678901' `
  -MeetingPassword '<MEETING_PASSWORD>' `
  -BotCount 4
```

Use the numeric meeting ID without spaces. `-BotCount` accepts 1-50; this is an
input limit, not a certified capacity. Choose a count validated on your host.
Bots launch five seconds apart; optionally pass `-JoinDelaySeconds 10`.
Each bot has a unique container-hostname-based name.
The bots use a fresh SDK JWT generated from the supplied key and secret.
Admit them from the waiting room if required and check audio/video in Zoom.
A running container alone does not establish a successful meeting join.

Run the same command with a different count to scale up or down. Changed
credentials or configuration can recreate existing bots. Use only one launcher
at a time per project. Bots do not automatically restart after exiting.

For separate meetings, pass a different `-ProjectName`, such as `demo-bots`,
and use that same name when stopping or viewing logs.

## Combine credentials into one string

Import the helper and create a connection string from the four values:

```powershell
Import-Module .\tools\connection-string.psm1
$connection = New-ZoomConnectionString `
  -ClientKey '<MEETING_SDK_CLIENT_KEY>' `
  -ClientSecret '<MEETING_SDK_CLIENT_SECRET>' `
  -MeetingId '12345678901' `
  -MeetingPassword '<MEETING_PASSWORD>'

.\start-bots.ps1 -ConnectionString $connection -BotCount 4
```

The helper also accepts the exact environment-variable names as parameter
aliases: `-ZOOM_MEETING_SDK_KEY`, `-ZOOM_MEETING_SDK_SECRET`,
`-ZOOM_MEETING_NUMBER`, and `-ZOOM_MEETING_PASSWORD`.

The format is `zoom1|<Base64 key>|<Base64 secret>|<Base64 meeting ID>|<Base64 password>`.
Each field is UTF-8 encoded before Base64 encoding. The separator is `|`, which
cannot occur in Base64, so original values can themselves contain `|`, spaces,
quotes, or other special characters without ambiguity.

To decode the string back into an object with the four environment-variable
names as properties:

```powershell
$values = ConvertFrom-ZoomConnectionString -ConnectionString $connection
# Access, for example, $values.ZOOM_MEETING_NUMBER without printing all secrets.
```

Use either `-ConnectionString` or the four individual start parameters, not both.
Malformed strings are rejected before Docker is called.
**Base64 is not encryption.** Anyone with the combined string can recover all
four values. Treat it as a secret; do not log it, commit it, or share it publicly.

## Stop bots

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\stop-bots.ps1
```

This allows 30 seconds for graceful SDK shutdown, then removes only this
package's `hoblzoom-release` project containers and network. No meeting
credentials are required. It does not end the Zoom meeting for other users.
The runtime image remains cached for the next launch.

For a custom project:

```powershell
.\stop-bots.ps1 -ProjectName demo-bots
```

## Status and troubleshooting

```powershell
$env:COMPOSE_DISABLE_ENV_FILE = '1'
$env:COMPOSE_ENV_FILES = ''
docker compose --project-name hoblzoom-release -f .\config\compose.yml ps -a
docker compose --project-name hoblzoom-release -f .\config\compose.yml logs --tail 100 bot
```

Start/stop commands resolve files relative to the scripts, not the current
directory. The manual Docker commands above should run from the extracted folder.
The launchers disable implicit dotenv loading and restore the caller's environment
on exit. Release Compose is self-contained and does not inherit test services.

Credentials are not written to a local `.env` by the launcher or printed by it.
They are passed through the process environment to Docker and can be seen by
users with Docker access. Literal command arguments may also remain in shell
history or process listings. Use your organization's approved secret-handling
procedure; do not share populated commands or container inspections.

Only distribute this SDK-containing package through approved internal channels.
`package-info.json` identifies the compiled binary; `checksums.json` records
file hashes. Capacity testing is available in the separate test bundle.
Packaging runs offline lifecycle tests, not a new live-meeting certification.
Previous stability runs completed with audio-send errors; this release does not
claim those errors are fixed or that receiver-side media quality is verified.
