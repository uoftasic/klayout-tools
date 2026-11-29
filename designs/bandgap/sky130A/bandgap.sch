v {xschem version=3.4.4 file_version=1.2
}
G {}
K {}
V {}
S {}
E {}
T {Opamp-regulated bandgap voltage reference} -170 -190 0 0 0.4 0.4 {}
C {bandgap_core.sym} 0 0 0 0 {name=xbandgap_core}
C {lab_pin.sym} -60 -30 0 0 {name=lbandgap_core_0 lab=V2}
C {lab_pin.sym} -60 0 0 0 {name=lbandgap_core_1 lab=V1}
C {lab_pin.sym} -60 30 0 0 {name=lbandgap_core_2 lab=BIAS}
C {lab_pin.sym} -60 60 0 0 {name=lbandgap_core_3 lab=CTRL}
C {lab_pin.sym} 60 0 0 1 {name=lbandgap_core_4 lab=VREF}
C {lab_pin.sym} 0 -45 0 0 {name=lbandgap_core_5 lab=VDD}
C {lab_pin.sym} 0 65 0 0 {name=lbandgap_core_6 lab=VSS}
C {ota5t.sym} 250 0 0 0 {name=xota5t}
C {lab_pin.sym} 190 -30 0 0 {name=lota5t_0 lab=V2}
C {lab_pin.sym} 190 0 0 0 {name=lota5t_1 lab=V1}
C {lab_pin.sym} 190 30 0 0 {name=lota5t_2 lab=BIAS}
C {lab_pin.sym} 310 0 0 1 {name=lota5t_3 lab=CTRL}
C {lab_pin.sym} 250 -45 0 0 {name=lota5t_4 lab=VDD}
C {lab_pin.sym} 250 45 0 0 {name=lota5t_5 lab=VSS}
C {iopin.sym} -110 100 0 0 {name=p0 lab=VDD}
C {iopin.sym} -110 135 0 0 {name=p1 lab=VSS}
C {opin.sym} -110 170 0 0 {name=p2 lab=VREF}
C {sky130_fd_pr/cap_mim_m3_1.sym} 125 120 0 0 {name=CC model=cap_mim_m3_1 W=22 L=22 MF=1 spiceprefix=X}
C {lab_pin.sym} 125 90 0 0 {name=lcc0 lab=CTRL}
C {lab_pin.sym} 125 150 0 1 {name=lcc1 lab=VSS}
