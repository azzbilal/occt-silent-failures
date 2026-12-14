# Does unifysamedom change its input? Own geometry, built from primitives (no BREP read).
# A: prism (height H) of a planar face: an arc of radius R from angle ALPHA counter-clockwise to
#    180 deg (the circle's XDirection is rotated to ALPHA), closed by a box below it.
# B: solid cylinder, radius R, same axis (Z), XDirection rotated to BETA, D longer at each end.
# raw = A fuse B. Each variant builds A, B and raw fresh, saves raw, runs unifysamedom on raw,
# then checks raw again and compares its saved BREP text before and after.
# Batch mode, prints everything:   DRAWEXE -b -f usd_input_check.tcl   (writes *.brep in the cwd)
pload MODELING
proc run {c} {
  if {[catch {uplevel #0 $c} r]} { puts "\[$c\] ERROR: $r" } else { puts "\[$c\] [string trim $r]" }
}
proc vol {s} {
  if {[catch {uplevel #0 "vprops $s 1e-9"} r]} { return "vprops error: $r" }
  regexp {Mass :\s+([-0-9.eE+]+)} $r -> m
  return $m
}
proc slurp {f} { set h [open $f r]; set d [read $h]; close $h; return $d }
proc c2d {f} { regexp {Curve2ds (\d+)} [slurp $f] -> n; return $n }

set PI [expr {acos(-1)}]
set H 80.0; set BOX_L 80.0; set BOX_Y 25.0

proc build {R alpha beta D} {
  global PI H BOX_L BOX_Y
  set a [expr {$alpha * $PI / 180.0}]
  set b [expr {$beta * $PI / 180.0}]
  set z0 [expr {-$H / 2.0}]
  set ca [expr {cos($a)}]; set sa [expr {sin($a)}]
  uplevel #0 "circle cA 0 0 $z0 0 0 1 $ca $sa 0 $R"
  uplevel #0 "trim tA cA 0 [expr {$PI - $a}]"
  uplevel #0 "mkedge e1 tA"
  set x0 [expr {$R * $ca}]; set y0 [expr {$R * $sa}]
  set pts [list [list [expr {-$R}] 0] [list [expr {-$BOX_L}] 0] [list [expr {-$BOX_L}] [expr {-$BOX_Y}]] \
               [list $x0 [expr {-$BOX_Y}]] [list $x0 $y0]]
  set i 0
  foreach p $pts { incr i; uplevel #0 "vertex v$i [lindex $p 0] [lindex $p 1] $z0" }
  set edges e1
  for {set k 1} {$k < 5} {incr k} {
    uplevel #0 "edge l$k v$k v[expr {$k + 1}]"
    lappend edges l$k
  }
  uplevel #0 "wire wA $edges"
  uplevel #0 "mkplane fA wA 1"
  uplevel #0 "prism A fA 0 0 $H"
  uplevel #0 "plane pB 0 0 [expr {-($H / 2.0 + $D)}] 0 0 1 [expr {cos($b)}] [expr {sin($b)}] 0"
  uplevel #0 "pcylinder B pB $R [expr {$H + 2 * $D}]"
  uplevel #0 "bclearobjects; bcleartools; baddobjects A; baddtools B; brunparallel 1"
  uplevel #0 "bapibop raw 1"
}

proc variant {tag R alpha beta D opts} {
  puts "=== $tag: R $R ALPHA $alpha BETA $beta D $D; unifysamedom r raw $opts"
  build $R $alpha $beta $D
  puts "A volume [vol A], B volume [vol B]"
  run "checkshape A"
  run "checkshape B"
  puts "raw before: volume [vol raw]"
  run "nbshapes raw -t"
  run "checkshape raw"
  uplevel #0 "save raw raw_before.brep"
  uplevel #0 "save A A_before.brep"
  uplevel #0 "save B B_before.brep"
  run "unifysamedom r raw $opts"
  uplevel #0 "save raw raw_after.brep"
  uplevel #0 "save A A_after.brep"
  uplevel #0 "save B B_after.brep"
  foreach s {raw A B} {
    set same [string equal [slurp ${s}_before.brep] [slurp ${s}_after.brep]]
    puts "$s BREP text unchanged by the call: $same (Curve2ds [c2d ${s}_before.brep] -> [c2d ${s}_after.brep])"
  }
  puts "raw after: volume [vol raw]"
  run "checkshape raw"
  run "checkshape A"
  run "checkshape B"
  puts "result r: volume [vol r]"
  run "nbshapes r -t"
  run "checkshape r"
}

puts "OCCT [lindex [split [dversion] \n] 0]"
run "help unifysamedom"
variant "main, concat on (+b)" 17.5 -30 0 3 "+b"
variant "main, concat off" 17.5 -30 0 3 ""
variant "main, safe input mode off (-nosafe), concat on" 17.5 -30 0 3 "-nosafe +b"
variant "control: ALPHA 0 (arc XDirection matches B)" 17.5 0 0 3 "+b"
variant "control: D 0 (no overhang)" 17.5 -30 0 0 "+b"
