# Study Data Output

The 2D and 3D study dashboards save participant data here for T1–T4. W0 is unrecorded practice and produces no study files.

- `<timestamp>_<2d|3d>_<participant_id>.json` — full session metadata, trials, sub-goals, and summary
- `<timestamp>_<2d|3d>_<participant_id>_trials.csv` — per-participant trial table (`T1`–`T4`)
- `<timestamp>_<2d|3d>_<participant_id>_goals.csv` — per-participant sub-goal breakdown
- `study_trials_master.csv` — combined scored trials (`T1`–`T4`) across all ended sessions
- `study_goals_master.csv` — combined scored sub-goals across all ended sessions
- `recordings/` — compressed 720p H.264 Unity screen recordings (`.mp4`) per trial
- `commands/` — spoken command transcripts, gaze targets, timings (`record.json`), and clips (`audio.wav`)

Override this path with the `GAZEVOICE_STUDIES_DIR` environment variable if needed.
