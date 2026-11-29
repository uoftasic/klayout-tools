# Compare a template with an OpenROAD .odb loaded via -db. Both designs
# must use the DBU of the tech LEF. Extra routed power pins are expected
# when the template delegates power to LibreLane.
proc outline {block} {
    set box [$block getDieArea]
    return [list [$box xMin] [$box yMin] [$box xMax] [$box yMax]]
}

proc ports {block} {
    set ports [dict create]
    foreach term [$block getBTerms] {
        set geometry {}
        foreach pin [$term getBPins] {
            foreach box [$pin getBoxes] {
                lappend geometry [list [[$box getTechLayer] getName] \
                    [$box xMin] [$box yMin] [$box xMax] [$box yMax]]
            }
        }
        dict set ports [$term getName] [list [$term getSigType] [$term getIoType] [lsort $geometry]]
    }
    return $ports
}

set routed [ord::get_db_block]
set db [odb::dbDatabase_create]
odb::read_lef $db $::env(RTL_TECH_LEF)
odb::read_def [$db getTech] $::env(RTL_TEMPLATE)
set drawn [[$db getChip] getBlock]

if {[$drawn getDbUnitsPerMicron] != [$routed getDbUnitsPerMicron] || [outline $drawn] ne [outline $routed]} {
    puts stderr "Die area differs from the template."
    exit 1
}
set expected [ports $drawn]
set actual [ports $routed]
set errors 0
dict for {name spec} $expected {
    if {![dict exists $actual $name]} {
        puts stderr "Pin $name is missing."
        incr errors
        continue
    }
    lassign $spec use direction geometry
    lassign [dict get $actual $name] actual_use actual_direction actual_geometry
    if {$actual_geometry ne $geometry || $actual_direction ne $direction ||
            ($use in {POWER GROUND} && $actual_use ne $use)} {
        puts stderr "Pin $name geometry, direction or supply use differs from the template."
        incr errors
    }
}
dict for {name spec} $actual {
    if {![dict exists $expected $name] && [lindex $spec 0] ni {POWER GROUND}} {
        puts stderr "Unexpected signal pin $name."
        incr errors
    }
}
if {$errors} {
    exit 1
}
puts "Die area, geometry and direction of all [dict size $expected] template pins match."
