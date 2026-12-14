# unifysamedom on usd_concat_S.brep (a tube with two crosswise slots, built from scratch) under
# several flag sets, each on a freshly restored S. Prints every result, so it works in batch mode:
#   DRAWEXE -b -f usd_concat_check.tcl      (run in the folder that holds usd_concat_S.brep)
# unifysamedom flags: -e no edge unification, -f no face unification, +b ConcatBSplines.
pload MODELING
proc run {c} {
  if {[catch {uplevel #0 $c} r]} { puts "\[$c\] ERROR: $r" } else { puts "\[$c\] [string trim $r]" }
}
proc vol {s} {
  if {[catch {uplevel #0 "vprops $s 1e-9"} r]} { return "vprops error: $r" }
  regexp {Mass :\s+([-0-9.eE+]+)} $r -> m
  return "volume $m"
}
proc report {tag s} {
  puts "RESULT $tag: [vol $s]"
  run "checkshape $s"
  run "maxtolerance $s"
}
puts "OCCT [lindex [split [dversion] \n] 0]"
run "restore usd_concat_S.brep S"
report "S" S
run "bopcheck S"
foreach {tag opts} {
  "edges faces concat (CadQuery clean)" "+b"
  "edges faces concat, internal edges allowed" "+b +i"
  "faces concat, no edges" "-e +b"
  "edges faces, no concat (DRAW default)" ""
} {
  run "restore usd_concat_S.brep S"
  run "unifysamedom r S $opts"
  report $tag r
}
run "restore usd_concat_S.brep S"
run "tcopy S Sc"
run "unifysamedom rc Sc +b"
report "tcopy (geometry copied), then +b" rc
run "restore usd_concat_S.brep S"
run "tcopy -n S Sn"
run "unifysamedom rn Sn +b"
report "tcopy -n (geometry shared), then +b" rn
