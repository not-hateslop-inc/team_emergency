"""Review-first browser driver; requires --db pointing at a demo database."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tools.validate_review_first_browser import main

if __name__=='__main__':main()
