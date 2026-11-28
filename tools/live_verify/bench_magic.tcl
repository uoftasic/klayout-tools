# Apply the dependency's batch DRC setup repeatedly to the same clips as KLayout.
source [file join $::env(KMP_TCL_DIR) kmp_job_common.tcl]
foreach dir [split $::env(LV_DIRS) \n] {
    set elapsed [kmp_job_us {
        kmp_job_read [file join $dir clip.gds]
        kmp_job_load CLIP
        box grow c 10um
        drc euclidean on
        drc style drc(full)
        drc check
        drc catchup
        set report [open [file join $dir magic.tsv] w]
        foreach {why boxes} [drc listall why] {
            set rule [string map {\t { } \n { } \r { }} $why]
            foreach box $boxes { puts $report "$rule\t[join $box \t]" }
        }
        close $report
    }]
    puts "LV_RESULT [expr {$elapsed / 1000000.0}] [cif scale out]"
    drc off
    select clear
    load LV_IDLE
    cellname delete CLIP
}
quit -noprompt
