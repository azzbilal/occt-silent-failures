# Cut b from a under every option, each run on freshly restored operands (L25: a boolean raises
# its operands' tolerances in place). Prints every result, so it works in batch mode:
#   DRAWEXE -b -f empty_cut_check.tcl      (run in the folder that holds a.brep and b.brep)
# Launcher on Windows (official OCCT 7.9.3 build): set THIRDPARTY_DIR to the absolute
# 3rdparty-vc14-64 folder, call env.bat vc14 win64, put 3rdparty-vc14-64\tcltk-8.6.15-x64\bin
# first on PATH (env.bat points TK_DIR at a build-machine folder), then run DRAWEXE.
pload MODELING
proc run {c} {
  if {[catch {uplevel #0 $c} r]} { puts "\[$c\] ERROR: $r" } else { puts "\[$c\] $r" }
}
proc vol {s} {
  if {[catch {uplevel #0 "vprops $s"} r]} { return "vprops error: $r" }
  regexp {Mass :\s+([-0-9.eE+]+)} $r -> m
  return "volume $m"
}
proc solids {s} {
  if {[catch {uplevel #0 "nbshapes $s"} r]} { return "nbshapes error: $r" }
  if {[regexp {SOLID\s*:\s*([0-9]+)} $r -> n]} { return "solids $n" }
  return "solids ?"
}
proc fresh {} {
  run "restore a.brep a"
  run "restore b.brep b"
}
puts "OCCT [lindex [split [dversion] \n] 0]"
fresh
foreach v {a b} {
  puts "$v: [vol $v], [solids $v]"
  run "checkshape $v"
  run "bopcheck $v"
}
run "bopargcheck a b -c"
foreach par {1 0} {
  fresh
  run "brunparallel $par"
  run "bcut r_$par a b"
  puts "RESULT bcut parallel=$par: [vol r_$par], [solids r_$par]"
}
foreach par {1 0} {
  fresh
  run "brunparallel $par"
  run "bclearobjects"
  run "bcleartools"
  run "baddobjects a"
  run "baddtools b"
  run "bfillds"
  run "bbop rb_$par 2"
  puts "RESULT bfillds/bbop parallel=$par: [vol rb_$par], [solids rb_$par]"
}
foreach par {1 0} {
  foreach fz {1e-6 1e-5 3e-5 1e-4} {
    fresh
    run "brunparallel $par"
    run "bfuzzyvalue $fz"
    run "bcut rf a b"
    puts "RESULT bcut parallel=$par fuzzy=$fz: [vol rf], [solids rf]"
    run "bfuzzyvalue 0"
  }
}
exit
