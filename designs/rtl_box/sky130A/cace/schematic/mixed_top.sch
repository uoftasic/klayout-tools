v {xschem version=3.4.8RC file_version=1.3}
G {}
K {}
V {}
S {}
F {}
E {}
T {CMOS input stage and the thermometer encoder as a gate-level netlist (thermometer_gl.spice), for simulation (SIM-2); the layout is mixed_top.sch} -160 -180 0 0 0.4 0.4 {}
C {sky130_fd_pr/pfet_01v8.sym} -200 -25 0 0 {name=MP L=0.3 W=2 nf=1 mult=1 m=1 model=pfet_01v8 spiceprefix=X}
C {lab_pin.sym} -220 -25 0 0 {name=lp_g lab=AIN}
C {lab_pin.sym} -180 5 0 1 {name=lp_d lab=BIT0}
C {lab_pin.sym} -180 -55 0 1 {name=lp_s lab=AVDD}
C {lab_pin.sym} -180 -25 0 1 {name=lp_b lab=AVDD}
C {sky130_fd_pr/nfet_01v8.sym} -200 85 0 0 {name=MN L=0.3 W=1 nf=1 mult=1 m=1 model=nfet_01v8 spiceprefix=X}
C {lab_pin.sym} -220 85 0 0 {name=ln_g lab=AIN}
C {lab_pin.sym} -180 55 0 1 {name=ln_d lab=BIT0}
C {lab_pin.sym} -180 115 0 1 {name=ln_s lab=VSS}
C {lab_pin.sym} -180 85 0 1 {name=ln_b lab=VSS}
C {thermometer_gl.sym} 120 30 0 0 {name=x1}
C {lab_pin.sym} 80 30 0 0 {name=lc lab=CLK}
C {lab_pin.sym} 120 -10 0 0 {name=li lab=IN[14:1],BIT0}
C {lab_pin.sym} 160 30 0 1 {name=lo lab=OUT[3:0]}
C {lab_pin.sym} 100 70 0 0 {name=ld lab=DVDD}
C {lab_pin.sym} 140 70 0 1 {name=ls lab=VSS}
C {ipin.sym} -365 -45 0 0 {name=p1 lab=AIN}
C {ipin.sym} -365 -20 0 0 {name=p2 lab=CLK}
C {ipin.sym} -365 5 0 0 {name=p3 lab=IN[14:1]}
C {opin.sym} -365 30 0 0 {name=p4 lab=OUT[3:0]}
C {iopin.sym} -365 55 0 0 {name=p5 lab=AVDD}
C {iopin.sym} -365 80 0 0 {name=p6 lab=DVDD}
C {iopin.sym} -365 105 0 0 {name=p7 lab=VSS}
