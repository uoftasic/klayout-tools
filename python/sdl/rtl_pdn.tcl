# Emit OpenDB power and ground stripe rectangles in database units.
set block [ord::get_db_block]
puts "RTL_DBU [$block getDbUnitsPerMicron]"
foreach net [$block getNets] {
    if {[$net getSigType] ni {POWER GROUND}} { continue }
    foreach wire [$net getSWires] {
        foreach box [$wire getWires] {
            if {[$box isVia]} { continue }
            puts "RTL_PDN [[$box getTechLayer] getName] [$box xMin] [$box yMin] [$box xMax] [$box yMax]"
        }
    }
}
