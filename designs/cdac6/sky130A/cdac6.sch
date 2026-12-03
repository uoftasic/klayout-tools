v {xschem version=3.4.4 file_version=1.2
}
G {}
K {}
V {}
S {}
E {}
T {6-bit binary-weighted capacitor DAC: common top plate, one bottom-plate pin per bit (sky130A)} -120 -260 0 0 0.4 0.4 {}
C {sky130_fd_pr/cap_mim_m3_1.sym} 0 0 0 0 {name=C0
model=cap_mim_m3_1
W=5
L=5
MF=1
spiceprefix=X
}
C {lab_pin.sym} 0 -30 0 1 {name=l1 sig_type=std_logic lab=TOP}
C {lab_pin.sym} 0 30 0 1 {name=l2 sig_type=std_logic lab=B0}
C {sky130_fd_pr/cap_mim_m3_1.sym} 200 0 0 0 {name=C1
model=cap_mim_m3_1
W=5
L=5
MF=2
spiceprefix=X
}
C {lab_pin.sym} 200 -30 0 1 {name=l3 sig_type=std_logic lab=TOP}
C {lab_pin.sym} 200 30 0 1 {name=l4 sig_type=std_logic lab=B1}
C {sky130_fd_pr/cap_mim_m3_1.sym} 400 0 0 0 {name=C2
model=cap_mim_m3_1
W=5
L=5
MF=4
spiceprefix=X
}
C {lab_pin.sym} 400 -30 0 1 {name=l5 sig_type=std_logic lab=TOP}
C {lab_pin.sym} 400 30 0 1 {name=l6 sig_type=std_logic lab=B2}
C {sky130_fd_pr/cap_mim_m3_1.sym} 600 0 0 0 {name=C3
model=cap_mim_m3_1
W=5
L=5
MF=8
spiceprefix=X
}
C {lab_pin.sym} 600 -30 0 1 {name=l7 sig_type=std_logic lab=TOP}
C {lab_pin.sym} 600 30 0 1 {name=l8 sig_type=std_logic lab=B3}
C {sky130_fd_pr/cap_mim_m3_1.sym} 800 0 0 0 {name=C4
model=cap_mim_m3_1
W=5
L=5
MF=16
spiceprefix=X
}
C {lab_pin.sym} 800 -30 0 1 {name=l9 sig_type=std_logic lab=TOP}
C {lab_pin.sym} 800 30 0 1 {name=l10 sig_type=std_logic lab=B4}
C {sky130_fd_pr/cap_mim_m3_1.sym} 1000 0 0 0 {name=C5
model=cap_mim_m3_1
W=5
L=5
MF=32
spiceprefix=X
}
C {lab_pin.sym} 1000 -30 0 1 {name=l11 sig_type=std_logic lab=TOP}
C {lab_pin.sym} 1000 30 0 1 {name=l12 sig_type=std_logic lab=B5}
C {ipin.sym} -200 -150 0 0 {name=p13 lab=B0}
C {ipin.sym} -200 -90 0 0 {name=p14 lab=B1}
C {ipin.sym} -200 -30 0 0 {name=p15 lab=B2}
C {ipin.sym} -200 30 0 0 {name=p16 lab=B3}
C {ipin.sym} -200 90 0 0 {name=p17 lab=B4}
C {ipin.sym} -200 150 0 0 {name=p18 lab=B5}
C {opin.sym} -200 210 0 0 {name=p19 lab=TOP}
