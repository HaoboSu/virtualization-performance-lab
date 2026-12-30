Rebuilding the 13 December 2026 preprint

The published working copy is formal_v2_academic_report.pdf. Building main.tex
produces main.pdf and leaves that copy unchanged. Run the following commands
from formal-v2/paper with a full TeX Live installation.

  pdflatex main.tex
  bibtex main
  pdflatex main.tex
  pdflatex main.tex

The source includes references.bib, the generated main.bbl and two vector
PDFs under figures/. Keep that directory structure when copying the source.
The PNG previews are for GitHub. LaTeX uses the vector PDFs.

Optional figure reproduction

Install matplotlib, numpy and pandas in a separate Python environment. From
formal-v2/paper, choose a new output directory and run

  python3 plots.py rebuilt-figures

The script reads the committed formal and pilot trial CSVs from ../results/.
Figure 1 summarizes ten trials per cell. Figure 2 estimates host-wide exits
from the normalized counter on 104 logical CPUs and shows paired differences.
The supplied vector PDFs are sufficient to compile the manuscript.
