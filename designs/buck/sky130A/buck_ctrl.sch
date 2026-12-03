v {xschem version=3.4.8RC file_version=1.2
}
G {}
K {}
V {}
S {}
E {}
T {Buck power stage with its PWM and dead-time controller (RTL-12)} -160 -180 0 0 0.4 0.4 {}
C {pwm_dt.sym} -100 0 0 0 {name=x1}
C {lab_pin.sym} -140 -20 0 0 {name=lc lab=CLK}
C {lab_pin.sym} -140 0 0 0 {name=lr lab=RST_N}
C {lab_pin.sym} -140 20 0 0 {name=ld lab=DUTY[3:0]}
C {lab_pin.sym} -60 -10 0 1 {name=lh lab=HS_ON}
C {lab_pin.sym} -60 10 0 1 {name=ll lab=LS_ON}
C {lab_pin.sym} -120 40 0 0 {name=lv lab=DVDD}
C {lab_pin.sym} -80 40 0 1 {name=lg lab=PGND}
C {buck.sym} 100 0 0 0 {name=xstage}
C {lab_pin.sym} 50 -10 0 0 {name=sh lab=HS_ON}
C {lab_pin.sym} 50 10 0 0 {name=sl lab=LS_ON}
C {lab_pin.sym} 150 0 0 1 {name=ss lab=SW}
C {lab_pin.sym} 100 -40 0 1 {name=sv lab=VIN}
C {lab_pin.sym} 100 40 0 1 {name=sg lab=PGND}
C {ipin.sym} -365 -45 0 0 {name=p1 lab=CLK}
C {ipin.sym} -365 -20 0 0 {name=p2 lab=RST_N}
C {ipin.sym} -365 5 0 0 {name=p3 lab=DUTY[3:0]}
C {opin.sym} -365 30 0 0 {name=p4 lab=SW}
C {iopin.sym} -365 55 0 0 {name=p5 lab=VIN}
C {iopin.sym} -365 80 0 0 {name=p6 lab=DVDD}
C {iopin.sym} -365 105 0 0 {name=p7 lab=PGND}
