# Third-party notices

Project license selection is pending. This file records third-party terms and does not license TRION source or assets.

| Component | Upstream license or source |
| --- | --- |
| FastAPI, Pydantic, React, React Router, Recharts, Tailwind CSS, Vite | MIT, see installed package notices and lock/requirements files |
| Uvicorn, NumPy, SciPy, scikit-learn, Joblib, psutil | BSD-family terms, see each package's included notices |
| TypeScript, Google ADK, Google GenAI SDK | Apache 2.0 |
| Lucide | ISC |
| Inter and JetBrains Mono | SIL Open Font License 1.1, distributed through Fontsource with their existing notices |

See the authoritative metadata in [frontend dependencies](frontend/package-lock.json) and [backend pins](requirements.txt). The local build serves installed font files. Retain their original notices with any future redistribution of a built bundle. The source release has no vendored dependency tree, model weights, databases, Windows libraries or speech binaries. Windows System.Speech uses the installed operating-system provider. No openWakeWord, Whisper or other downloaded speech asset is shipped. The Obsidian HUD is implemented in repository SVG and CSS. Documentation PNGs derive from the actual UI with labeled isolated fixtures.
Numerical wheels can include code under additional licenses. For example, the installed NumPy metadata also names 0BSD, MIT, Zlib and CC0-1.0 alongside BSD-3-Clause. Use the wheel's included notices if redistributing binaries.

The native portable archive includes Microsoft WebView2 SDK redistribution material from the pinned package, with its Microsoft license and notices. It uses the installed Evergreen runtime and includes both fonts' original SIL OFL notices.
