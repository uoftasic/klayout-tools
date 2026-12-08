v {xschem version=3.4.4 file_version=1.2
}
G {}
K {}
V {}
S {}
E {}
T {Two-phase non-overlapping clock: standard-cell NOR latch and delays, transistor output drivers (sky130A)} -120 -260 0 0 0.4 0.4 {}
C {sky130_stdcells/inv_1.sym} 0 0 0 0 {name=x1
VGND=VSS
VNB=VSS
VPB=VDD
VPWR=VDD
prefix=sky130_fd_sc_hd__
}
C {lab_pin.sym} -40 0 0 0 {name=l1 sig_type=std_logic lab=CLK}
C {lab_pin.sym} 40 0 0 1 {name=l2 sig_type=std_logic lab=CLKB}
C {sky130_stdcells/nor2_1.sym} 200 0 0 0 {name=x2
VGND=VSS
VNB=VSS
VPB=VDD
VPWR=VDD
prefix=sky130_fd_sc_hd__
}
C {lab_pin.sym} 140 -20 0 0 {name=l3 sig_type=std_logic lab=CLK}
C {lab_pin.sym} 140 20 0 0 {name=l4 sig_type=std_logic lab=D2}
C {lab_pin.sym} 260 0 0 1 {name=l5 sig_type=std_logic lab=A1}
C {sky130_stdcells/inv_2.sym} 400 0 0 0 {name=x3
VGND=VSS
VNB=VSS
VPB=VDD
VPWR=VDD
prefix=sky130_fd_sc_hd__
}
C {lab_pin.sym} 360 0 0 0 {name=l6 sig_type=std_logic lab=A1}
C {lab_pin.sym} 440 0 0 1 {name=l7 sig_type=std_logic lab=A2}
C {sky130_stdcells/dlygate4sd3_1.sym} 600 0 0 0 {name=x4
VGND=VSS
VNB=VSS
VPB=VDD
VPWR=VDD
prefix=sky130_fd_sc_hd__
}
C {lab_pin.sym} 560 0 0 0 {name=l8 sig_type=std_logic lab=A1}
C {lab_pin.sym} 640 0 0 1 {name=l9 sig_type=std_logic lab=D1}
C {sky130_stdcells/nor2_1.sym} 800 0 0 0 {name=x5
VGND=VSS
VNB=VSS
VPB=VDD
VPWR=VDD
prefix=sky130_fd_sc_hd__
}
C {lab_pin.sym} 740 -20 0 0 {name=l10 sig_type=std_logic lab=CLKB}
C {lab_pin.sym} 740 20 0 0 {name=l11 sig_type=std_logic lab=D1}
C {lab_pin.sym} 860 0 0 1 {name=l12 sig_type=std_logic lab=B1}
C {sky130_stdcells/inv_2.sym} 1000 0 0 0 {name=x6
VGND=VSS
VNB=VSS
VPB=VDD
VPWR=VDD
prefix=sky130_fd_sc_hd__
}
C {lab_pin.sym} 960 0 0 0 {name=l13 sig_type=std_logic lab=B1}
C {lab_pin.sym} 1040 0 0 1 {name=l14 sig_type=std_logic lab=B2}
C {sky130_stdcells/dlygate4sd3_1.sym} 1200 0 0 0 {name=x7
VGND=VSS
VNB=VSS
VPB=VDD
VPWR=VDD
prefix=sky130_fd_sc_hd__
}
C {lab_pin.sym} 1160 0 0 0 {name=l15 sig_type=std_logic lab=B1}
C {lab_pin.sym} 1240 0 0 1 {name=l16 sig_type=std_logic lab=D2}
C {sky130_fd_pr/pfet_01v8.sym} 1400 0 0 0 {name=M1
L=0.15
W=8
nf=4
mult=1
m=1
model=pfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 1420 30 0 1 {name=l17 sig_type=std_logic lab=PH1}
C {lab_pin.sym} 1380 0 0 0 {name=l18 sig_type=std_logic lab=A2}
C {lab_pin.sym} 1420 -30 0 1 {name=l19 sig_type=std_logic lab=VDD}
C {lab_pin.sym} 1420 0 0 1 {name=l20 sig_type=std_logic lab=VDD}
C {sky130_fd_pr/nfet_01v8.sym} 1600 0 0 0 {name=M2
L=0.15
W=4
nf=2
mult=1
m=1
model=nfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 1620 -30 0 1 {name=l21 sig_type=std_logic lab=PH1}
C {lab_pin.sym} 1580 0 0 0 {name=l22 sig_type=std_logic lab=A2}
C {lab_pin.sym} 1620 30 0 1 {name=l23 sig_type=std_logic lab=VSS}
C {lab_pin.sym} 1620 0 0 1 {name=l24 sig_type=std_logic lab=VSS}
C {sky130_fd_pr/pfet_01v8.sym} 1800 0 0 0 {name=M3
L=0.15
W=8
nf=4
mult=1
m=1
model=pfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 1820 30 0 1 {name=l25 sig_type=std_logic lab=PH2}
C {lab_pin.sym} 1780 0 0 0 {name=l26 sig_type=std_logic lab=B2}
C {lab_pin.sym} 1820 -30 0 1 {name=l27 sig_type=std_logic lab=VDD}
C {lab_pin.sym} 1820 0 0 1 {name=l28 sig_type=std_logic lab=VDD}
C {sky130_fd_pr/nfet_01v8.sym} 2000 0 0 0 {name=M4
L=0.15
W=4
nf=2
mult=1
m=1
model=nfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 2020 -30 0 1 {name=l29 sig_type=std_logic lab=PH2}
C {lab_pin.sym} 1980 0 0 0 {name=l30 sig_type=std_logic lab=B2}
C {lab_pin.sym} 2020 30 0 1 {name=l31 sig_type=std_logic lab=VSS}
C {lab_pin.sym} 2020 0 0 1 {name=l32 sig_type=std_logic lab=VSS}
C {ipin.sym} -200 -150 0 0 {name=p33 lab=CLK}
C {opin.sym} -200 -90 0 0 {name=p34 lab=PH1}
C {opin.sym} -200 -30 0 0 {name=p35 lab=PH2}
C {iopin.sym} -200 30 0 0 {name=p36 lab=VDD}
C {iopin.sym} -200 90 0 0 {name=p37 lab=VSS}
