v {xschem version=3.4.4 file_version=1.2
}
G {}
K {}
V {}
S {}
E {}
T {LDO: 5T OTA error amplifier, pMOS pass device, poly divider (VOUT = 1.5 VREF) (sky130A)} -120 -260 0 0 0.4 0.4 {}
C {sky130_fd_pr/nfet_01v8.sym} 0 0 0 0 {name=M1
L=0.5
W=4
nf=2
mult=1
m=1
model=nfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 20 -30 0 1 {name=l1 sig_type=std_logic lab=N1}
C {lab_pin.sym} -20 0 0 0 {name=l2 sig_type=std_logic lab=FB}
C {lab_pin.sym} 20 30 0 1 {name=l3 sig_type=std_logic lab=TAIL}
C {lab_pin.sym} 20 0 0 1 {name=l4 sig_type=std_logic lab=VSS}
C {sky130_fd_pr/nfet_01v8.sym} 200 0 0 0 {name=M2
L=0.5
W=4
nf=2
mult=1
m=1
model=nfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 220 -30 0 1 {name=l5 sig_type=std_logic lab=PG}
C {lab_pin.sym} 180 0 0 0 {name=l6 sig_type=std_logic lab=VREF}
C {lab_pin.sym} 220 30 0 1 {name=l7 sig_type=std_logic lab=TAIL}
C {lab_pin.sym} 220 0 0 1 {name=l8 sig_type=std_logic lab=VSS}
C {sky130_fd_pr/pfet_01v8.sym} 400 0 0 0 {name=M3
L=0.5
W=8
nf=2
mult=1
m=1
model=pfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 420 30 0 1 {name=l9 sig_type=std_logic lab=N1}
C {lab_pin.sym} 380 0 0 0 {name=l10 sig_type=std_logic lab=N1}
C {lab_pin.sym} 420 -30 0 1 {name=l11 sig_type=std_logic lab=VIN}
C {lab_pin.sym} 420 0 0 1 {name=l12 sig_type=std_logic lab=VIN}
C {sky130_fd_pr/pfet_01v8.sym} 600 0 0 0 {name=M4
L=0.5
W=8
nf=2
mult=1
m=1
model=pfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 620 30 0 1 {name=l13 sig_type=std_logic lab=PG}
C {lab_pin.sym} 580 0 0 0 {name=l14 sig_type=std_logic lab=N1}
C {lab_pin.sym} 620 -30 0 1 {name=l15 sig_type=std_logic lab=VIN}
C {lab_pin.sym} 620 0 0 1 {name=l16 sig_type=std_logic lab=VIN}
C {sky130_fd_pr/nfet_01v8.sym} 800 0 0 0 {name=M5
L=2
W=4
nf=2
mult=1
m=1
model=nfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 820 -30 0 1 {name=l17 sig_type=std_logic lab=TAIL}
C {lab_pin.sym} 780 0 0 0 {name=l18 sig_type=std_logic lab=VBIAS}
C {lab_pin.sym} 820 30 0 1 {name=l19 sig_type=std_logic lab=VSS}
C {lab_pin.sym} 820 0 0 1 {name=l20 sig_type=std_logic lab=VSS}
C {sky130_fd_pr/pfet_01v8.sym} 1000 0 0 0 {name=MP
L=0.15
W=50
nf=10
mult=8
m=8
model=pfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 1020 30 0 1 {name=l21 sig_type=std_logic lab=VOUT}
C {lab_pin.sym} 980 0 0 0 {name=l22 sig_type=std_logic lab=PG}
C {lab_pin.sym} 1020 -30 0 1 {name=l23 sig_type=std_logic lab=VIN}
C {lab_pin.sym} 1020 0 0 1 {name=l24 sig_type=std_logic lab=VIN}
C {sky130_fd_pr/res_xhigh_po_0p35.sym} 1200 0 0 0 {name=RT
L=20
model=res_xhigh_po_0p35
spiceprefix=X
mult=1
}
C {lab_pin.sym} 1200 -30 0 1 {name=l25 sig_type=std_logic lab=VOUT}
C {lab_pin.sym} 1200 30 0 1 {name=l26 sig_type=std_logic lab=FB}
C {lab_pin.sym} 1180 0 0 1 {name=l27 sig_type=std_logic lab=VSS}
C {sky130_fd_pr/res_xhigh_po_0p35.sym} 1400 0 0 0 {name=RB1
L=20
model=res_xhigh_po_0p35
spiceprefix=X
mult=1
}
C {lab_pin.sym} 1400 -30 0 1 {name=l28 sig_type=std_logic lab=FB}
C {lab_pin.sym} 1400 30 0 1 {name=l29 sig_type=std_logic lab=RM}
C {lab_pin.sym} 1380 0 0 1 {name=l30 sig_type=std_logic lab=VSS}
C {sky130_fd_pr/res_xhigh_po_0p35.sym} 1600 0 0 0 {name=RB2
L=20
model=res_xhigh_po_0p35
spiceprefix=X
mult=1
}
C {lab_pin.sym} 1600 -30 0 1 {name=l31 sig_type=std_logic lab=RM}
C {lab_pin.sym} 1600 30 0 1 {name=l32 sig_type=std_logic lab=VSS}
C {lab_pin.sym} 1580 0 0 1 {name=l33 sig_type=std_logic lab=VSS}
C {ipin.sym} -200 -150 0 0 {name=p34 lab=VREF}
C {ipin.sym} -200 -90 0 0 {name=p35 lab=VBIAS}
C {opin.sym} -200 -30 0 0 {name=p36 lab=VOUT}
C {iopin.sym} -200 30 0 0 {name=p37 lab=VIN}
C {iopin.sym} -200 90 0 0 {name=p38 lab=VSS}
