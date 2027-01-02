# Archived Legacy Views (ZE-28.8)

These 8 legacy view components were no longer reachable from `src/main.tsx` / `src/app/App.tsx` and have been superseded by the unified studio architecture (`ShortVideoGeneratorLibrary`, `VideoEditDashboard`, `ProjectsView`, and `CreativeStudioView`).

They are preserved here solely for historical reference and existing legacy Vitest regression suites. Do not import them from active application code.

| Archived View | Superseded By |
| :--- | :--- |
| `analysis/AnalysisWorkspace.tsx` | `VideoEditDashboard` Analysis Tab |
| `exports/ExportStudio.tsx` | `VideoEditDashboard` Generated Videos Tab |
| `highlights/HighlightsWorkspace.tsx` | `VideoEditDashboard` Highlights / Scripts |
| `media/MediaLibraryView.tsx` | `ShortVideoGeneratorLibrary` |
| `projects/ProjectsManager.tsx` | `ProjectsView` |
| `reframing/ReframingWorkspace.tsx` | `VideoEditDashboard` Framing Controls |
| `studio/SingleVideoStudio.tsx` | `VideoEditDashboard` |
| `voiceStudio/VoiceStudioView.tsx` | `GenerateShortModal` Voice & Avatar Panel |
