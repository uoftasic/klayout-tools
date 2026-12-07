v {xschem version=3.4.8RC file_version=1.2
}
G {}
K {}
V {}
S {}
E {}
C {inv.sym} 0 0 0 0 {name=x1}
C {lab_pin.sym} -40 0 0 0 {name=l1 sig_type=std_logic lab=in}
C {lab_pin.sym} 40 0 0 1 {name=l2 sig_type=std_logic lab=out}
C {lab_pin.sym} 0 -40 0 0 {name=l3 sig_type=std_logic lab=vdd}
C {lab_pin.sym} 0 40 0 0 {name=l4 sig_type=std_logic lab=0}
C {vsource.sym} -300 0 0 0 {name=VDD value=1.8 savecurrent=false lvs_ignore=open}
C {lab_pin.sym} -300 -30 0 0 {name=l5 sig_type=std_logic lab=vdd}
C {lab_pin.sym} -300 30 0 0 {name=l6 sig_type=std_logic lab=0}
C {vsource.sym} -200 0 0 0 {name=VIN value="PULSE(0 1.8 1n 100p 100p 5n 10n)" savecurrent=false lvs_ignore=open}
C {lab_pin.sym} -200 -30 0 0 {name=l7 sig_type=std_logic lab=in}
C {lab_pin.sym} -200 30 0 0 {name=l8 sig_type=std_logic lab=0}
C {code_shown.sym} 100 -200 0 0 {name=SIMMODELS only_toplevel=true
value="tcleval(* kt-sim-config tb_inv.sim.json sha256=9da9e7bb0d2b555410f6b1b5fb8e53356195183fbf22e5934f7340c93669c5fb
.lib $::env(PDK_ROOT)/sky130A/libs.tech/ngspice/sky130.lib.spice tt
.temp 27
)"}
C {code_shown.sym} 100 -100 0 0 {name=SIMCMD only_toplevel=true
value="* kt-sim-config tb_inv.sim.json sha256=9da9e7bb0d2b555410f6b1b5fb8e53356195183fbf22e5934f7340c93669c5fb
.control
save all
op
write tb_inv.raw
set appendwrite
tran 10p 20n
write tb_inv.raw
meas tran tpd_hl trig v(in) val=0.9 rise=1 targ v(out) val=0.9 fall=1
.endc
"}
