Formal-v2 Bare-Metal Virtualization Isolation Study — LaTeX Source Package
===========================================================================

Contents:
  main.tex                                   Primary two-column LaTeX manuscript (arXiv / Workshop ready)
  references.bib                             Complete BibTeX bibliography (8 references)
  main.bbl                                   Pre-generated bibliography file (required by arXiv compiler)
  figures/fig1_formal_v2_main_2x2.pdf        Vector Figure 1 (used automatically by pdflatex)
  figures/fig1_formal_v2_main_2x2.png        300 DPI raster backup of Figure 1
  figures/fig2_formal_v2_vmexits_crossarch.pdf  Vector Figure 2 (used automatically by pdflatex)
  figures/fig2_formal_v2_vmexits_crossarch.png  300 DPI raster backup of Figure 2

How to Compile:
1. Overleaf:
   Upload this ZIP directly via "New Project -> Upload Project" and compile with pdfLaTeX.

2. arXiv Submission (cs.OS / cs.PF):
   Upload this ZIP directly to arXiv's source upload step. Because `main.bbl` is pre-included
   and all figures are provided as vector PDFs, arXiv's TeX Live engine compiles `main.tex`
   cleanly out of the box.

3. Local Command Line (TeX Live / MiKTeX):
   pdflatex main.tex
   bibtex main
   pdflatex main.tex
   pdflatex main.tex
