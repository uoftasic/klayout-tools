v {xschem version=3.4.4 file_version=1.2
}
G {}
K {}
V {}
S {}
E {}
T {Bandgap current mirror, PNPs and startup (sky130A)} -120 -260 0 0 0.4 0.4 {}
C {sky130_fd_pr/pfet_01v8.sym} 0 0 0 0 {name=MP1
L=1
W=4
nf=2
mult=1
m=1
model=pfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 20 30 0 1 {name=l1 sig_type=std_logic lab=V1}
C {lab_pin.sym} -20 0 0 0 {name=l2 sig_type=std_logic lab=CTRL}
C {lab_pin.sym} 20 -30 0 1 {name=l3 sig_type=std_logic lab=VDD}
C {lab_pin.sym} 20 0 0 1 {name=l4 sig_type=std_logic lab=VDD}
C {sky130_fd_pr/pfet_01v8.sym} 200 0 0 0 {name=MP2
L=1
W=4
nf=2
mult=1
m=1
model=pfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 220 30 0 1 {name=l5 sig_type=std_logic lab=V2}
C {lab_pin.sym} 180 0 0 0 {name=l6 sig_type=std_logic lab=CTRL}
C {lab_pin.sym} 220 -30 0 1 {name=l7 sig_type=std_logic lab=VDD}
C {lab_pin.sym} 220 0 0 1 {name=l8 sig_type=std_logic lab=VDD}
C {sky130_fd_pr/pfet_01v8.sym} 400 0 0 0 {name=MPR1
L=1
W=4
nf=2
mult=1
m=1
model=pfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 420 30 0 1 {name=l9 sig_type=std_logic lab=VREF}
C {lab_pin.sym} 380 0 0 0 {name=l10 sig_type=std_logic lab=CTRL}
C {lab_pin.sym} 420 -30 0 1 {name=l11 sig_type=std_logic lab=VDD}
C {lab_pin.sym} 420 0 0 1 {name=l12 sig_type=std_logic lab=VDD}
C {sky130_fd_pr/pfet_01v8.sym} 600 0 0 0 {name=MPR2
L=1
W=4
nf=2
mult=1
m=1
model=pfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 620 30 0 1 {name=l13 sig_type=std_logic lab=VREF}
C {lab_pin.sym} 580 0 0 0 {name=l14 sig_type=std_logic lab=CTRL}
C {lab_pin.sym} 620 -30 0 1 {name=l15 sig_type=std_logic lab=VDD}
C {lab_pin.sym} 620 0 0 1 {name=l16 sig_type=std_logic lab=VDD}
C {sky130_fd_pr/res_xhigh_po_0p35.sym} 800 0 0 0 {name=RBI1
L=11.84
model=res_xhigh_po_0p35
spiceprefix=X
mult=1
}
C {lab_pin.sym} 800 -30 0 1 {name=l17 sig_type=std_logic lab=VDD}
C {lab_pin.sym} 800 30 0 1 {name=l18 sig_type=std_logic lab=RBI_MID}
C {lab_pin.sym} 780 0 0 1 {name=l19 sig_type=std_logic lab=VSS}
C {sky130_fd_pr/res_xhigh_po_0p35.sym} 1000 0 0 0 {name=RBI2
L=11.84
model=res_xhigh_po_0p35
spiceprefix=X
mult=1
}
C {lab_pin.sym} 1000 -30 0 1 {name=l20 sig_type=std_logic lab=RBI_MID}
C {lab_pin.sym} 1000 30 0 1 {name=l21 sig_type=std_logic lab=BIAS}
C {lab_pin.sym} 980 0 0 1 {name=l22 sig_type=std_logic lab=VSS}
C {sky130_fd_pr/nfet_01v8.sym} 1200 0 0 0 {name=MB
L=2
W=4
nf=2
mult=1
m=1
model=nfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 1220 -30 0 1 {name=l23 sig_type=std_logic lab=BIAS}
C {lab_pin.sym} 1180 0 0 0 {name=l24 sig_type=std_logic lab=BIAS}
C {lab_pin.sym} 1220 30 0 1 {name=l25 sig_type=std_logic lab=VSS}
C {lab_pin.sym} 1220 0 0 1 {name=l26 sig_type=std_logic lab=VSS}
C {sky130_fd_pr/pfet_01v8.sym} 1400 0 0 0 {name=MSP
L=1
W=1
nf=1
mult=1
m=1
model=pfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 1420 30 0 1 {name=l27 sig_type=std_logic lab=START}
C {lab_pin.sym} 1380 0 0 0 {name=l28 sig_type=std_logic lab=VREF}
C {lab_pin.sym} 1420 -30 0 1 {name=l29 sig_type=std_logic lab=VDD}
C {lab_pin.sym} 1420 0 0 1 {name=l30 sig_type=std_logic lab=VDD}
C {sky130_fd_pr/nfet_01v8.sym} 1600 0 0 0 {name=MSN
L=0.5
W=4
nf=2
mult=1
m=1
model=nfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 1620 -30 0 1 {name=l31 sig_type=std_logic lab=START}
C {lab_pin.sym} 1580 0 0 0 {name=l32 sig_type=std_logic lab=VREF}
C {lab_pin.sym} 1620 30 0 1 {name=l33 sig_type=std_logic lab=VSS}
C {lab_pin.sym} 1620 0 0 1 {name=l34 sig_type=std_logic lab=VSS}
C {sky130_fd_pr/nfet_01v8.sym} 1800 0 0 0 {name=MS
L=3
W=0.42
nf=1
mult=1
m=1
model=nfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 1820 -30 0 1 {name=l35 sig_type=std_logic lab=CTRL}
C {lab_pin.sym} 1780 0 0 0 {name=l36 sig_type=std_logic lab=START}
C {lab_pin.sym} 1820 30 0 1 {name=l37 sig_type=std_logic lab=VSS}
C {lab_pin.sym} 1820 0 0 1 {name=l38 sig_type=std_logic lab=VSS}
C {sky130_fd_pr/res_xhigh_po_0p35.sym} 2000 0 0 0 {name=RA1
L=1.6
model=res_xhigh_po_0p35
spiceprefix=X
mult=1
}
C {lab_pin.sym} 2000 -30 0 1 {name=l39 sig_type=std_logic lab=V2}
C {lab_pin.sym} 2000 30 0 1 {name=l40 sig_type=std_logic lab=PA}
C {lab_pin.sym} 1980 0 0 1 {name=l41 sig_type=std_logic lab=VSS}
C {sky130_fd_pr/res_xhigh_po_0p35.sym} 2200 0 0 0 {name=RA2
L=1.6
model=res_xhigh_po_0p35
spiceprefix=X
mult=1
}
C {lab_pin.sym} 2200 -30 0 1 {name=l42 sig_type=std_logic lab=PA}
C {lab_pin.sym} 2200 30 0 1 {name=l43 sig_type=std_logic lab=E2}
C {lab_pin.sym} 2180 0 0 1 {name=l44 sig_type=std_logic lab=VSS}
C {sky130_fd_pr/res_xhigh_po_0p35.sym} 2400 0 0 0 {name=RB1
L=1.6
model=res_xhigh_po_0p35
spiceprefix=X
mult=1
}
C {lab_pin.sym} 2400 -30 0 1 {name=l45 sig_type=std_logic lab=VREF}
C {lab_pin.sym} 2400 30 0 1 {name=l46 sig_type=std_logic lab=PB1}
C {lab_pin.sym} 2380 0 0 1 {name=l47 sig_type=std_logic lab=VSS}
C {sky130_fd_pr/res_xhigh_po_0p35.sym} 2600 0 0 0 {name=RB2
L=1.6
model=res_xhigh_po_0p35
spiceprefix=X
mult=1
}
C {lab_pin.sym} 2600 -30 0 1 {name=l48 sig_type=std_logic lab=PB1}
C {lab_pin.sym} 2600 30 0 1 {name=l49 sig_type=std_logic lab=PB2}
C {lab_pin.sym} 2580 0 0 1 {name=l50 sig_type=std_logic lab=VSS}
C {sky130_fd_pr/res_xhigh_po_0p35.sym} 2800 0 0 0 {name=RB3
L=1.6
model=res_xhigh_po_0p35
spiceprefix=X
mult=1
}
C {lab_pin.sym} 2800 -30 0 1 {name=l51 sig_type=std_logic lab=PB2}
C {lab_pin.sym} 2800 30 0 1 {name=l52 sig_type=std_logic lab=PB3}
C {lab_pin.sym} 2780 0 0 1 {name=l53 sig_type=std_logic lab=VSS}
C {sky130_fd_pr/res_xhigh_po_0p35.sym} 3000 0 0 0 {name=RB4
L=1.6
model=res_xhigh_po_0p35
spiceprefix=X
mult=1
}
C {lab_pin.sym} 3000 -30 0 1 {name=l54 sig_type=std_logic lab=PB3}
C {lab_pin.sym} 3000 30 0 1 {name=l55 sig_type=std_logic lab=PB4}
C {lab_pin.sym} 2980 0 0 1 {name=l56 sig_type=std_logic lab=VSS}
C {sky130_fd_pr/res_xhigh_po_0p35.sym} 3200 0 0 0 {name=RB5
L=1.6
model=res_xhigh_po_0p35
spiceprefix=X
mult=1
}
C {lab_pin.sym} 3200 -30 0 1 {name=l57 sig_type=std_logic lab=PB4}
C {lab_pin.sym} 3200 30 0 1 {name=l58 sig_type=std_logic lab=PB5}
C {lab_pin.sym} 3180 0 0 1 {name=l59 sig_type=std_logic lab=VSS}
C {sky130_fd_pr/res_xhigh_po_0p35.sym} 3400 0 0 0 {name=RB6
L=1.6
model=res_xhigh_po_0p35
spiceprefix=X
mult=1
}
C {lab_pin.sym} 3400 -30 0 1 {name=l60 sig_type=std_logic lab=PB5}
C {lab_pin.sym} 3400 30 0 1 {name=l61 sig_type=std_logic lab=ER}
C {lab_pin.sym} 3380 0 0 1 {name=l62 sig_type=std_logic lab=VSS}
C {opin.sym} -200 -150 0 0 {name=p63 lab=V2}
C {opin.sym} -200 -90 0 0 {name=p64 lab=V1}
C {opin.sym} -200 -30 0 0 {name=p65 lab=BIAS}
C {ipin.sym} -200 30 0 0 {name=p66 lab=CTRL}
C {opin.sym} -200 90 0 0 {name=p67 lab=VREF}
C {iopin.sym} -200 150 0 0 {name=p68 lab=VDD}
C {iopin.sym} -200 210 0 0 {name=p69 lab=VSS}
C {sky130_fd_pr/pnp_05v5.sym} 0 160 0 0 {name=Q1 model=pnp_05v5_W0p68L0p68 m=1 spiceprefix=X}
C {lab_pin.sym} -20 160 0 0 {name=lq0_0 lab=VSS}
C {lab_pin.sym} 20 190 0 1 {name=lq0_1 lab=VSS}
C {lab_pin.sym} 20 130 0 1 {name=lq0_2 lab=V1}
C {sky130_fd_pr/pnp_05v5.sym} 280 160 0 0 {name=Q2 model=pnp_05v5_W3p40L3p40 m=1 spiceprefix=X}
C {lab_pin.sym} 260 160 0 0 {name=lq1_0 lab=VSS}
C {lab_pin.sym} 300 190 0 1 {name=lq1_1 lab=VSS}
C {lab_pin.sym} 300 130 0 1 {name=lq1_2 lab=E2}
C {sky130_fd_pr/pnp_05v5.sym} 560 160 0 0 {name=QR model=pnp_05v5_W0p68L0p68 m=1 spiceprefix=X}
C {lab_pin.sym} 540 160 0 0 {name=lq2_0 lab=VSS}
C {lab_pin.sym} 580 190 0 1 {name=lq2_1 lab=VSS}
C {lab_pin.sym} 580 130 0 1 {name=lq2_2 lab=ER}
