# Additional permission for Intel IPP

Copyright (c) 2026 Mo Hilaly

Underprint's own code is under the GNU Affero General Public License, version 3 only (`LICENSE`), with this additional permission:

> **Additional permission under GNU AGPL version 3 section 7**
>
> If you modify this Program, or any covered work, by linking or combining it with Intel(R) Integrated Performance Primitives (or a modified version of that library), containing parts covered by the terms of the Intel Simplified Software License, the licensors of this Program grant you additional permission to convey the resulting work.

## What it means

The OpenCV package that Underprint uses on Windows has Intel IPP compiled into it. Intel lets anyone pass IPP on, but only as a finished program, without its source. With this permission you may share a Windows build of Underprint, changed or not, that has IPP inside.

- Everything else in the licence stays as it is. You still give the source of Underprint and of your changes.
- Intel's own terms still apply to IPP. Keep `packaging/licenses/intel-ipp.txt` with your build: the build puts it in the app.
- It covers Underprint's own code. The parts made by others keep their own licences (`THIRD-PARTY-NOTICES.md`).
- You may leave this permission out of your changed version, as section 7 says.

The wording is the GNU project's own for this case: <https://www.gnu.org/licenses/gpl-faq.html#GPLIncompatibleLibs>. The quoted text is the permission; this explanation adds nothing to it.
