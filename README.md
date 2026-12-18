# Jupyter Scroll Screenshot

A zero-dependency Windows desktop app that scrolls your Jupyter Notebook (or any browser/editor window) from top to bottom and saves screenshots in sequential order (`jupyter_001.png`, `jupyter_002.png`, ...) inside a folder.

## How to Run

Double-click **`run_app.bat`** or run:

```powershell
python main.py
```

## How to Capture Your Jupyter Notebook

1. Open your Jupyter Notebook in your browser or editor.
2. Open **Jupyter Scroll Screenshot** (`run_app.bat`).
3. Pick where to save the folder (defaults to `Pictures\JupyterScreenshots`).
4. Choose **What to Capture**:
   - **Full Screen**: Captures the whole screen.
   - **Select Region**: Lets you drag a box around just your Jupyter cells (excludes browser tabs and taskbar).
   - **Target Window**: Picks your browser/Jupyter window and automatically focuses it before scrolling.
5. Keep **Scroll to top before capturing** and **Auto-stop when bottom of page is reached** checked.
6. Click **Start Capture** (press **ESC** anytime to stop early).

## Optional CLI Mode

```powershell
python main.py --cli --output "C:\path\to\folder" --countdown 4
```
