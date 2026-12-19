"""Put the 5 real test files in ./samples (for tools/check_run.py) (4 are in the repo, en.pptx is downloaded, checksum checked)."""
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import FIX, remote  # noqa: E402

os.makedirs('samples', exist_ok=True)
for name in ('fr.docx', 'it.docx', 'nl.docx', 'de.xlsx'):
    shutil.copy(os.path.join(FIX, 'real', name), os.path.join('samples', name))
p = remote('en.pptx')
if not p:
    sys.exit('could not download en.pptx (https://www.sodha.be/api/access/datafile/6688); run without it')
shutil.copy(p, os.path.join('samples', 'en.pptx'))
print('samples/: ' + ', '.join(sorted(os.listdir('samples'))))
