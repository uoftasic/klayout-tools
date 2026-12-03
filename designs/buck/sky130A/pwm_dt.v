// PWM with dead time for the buck stage (RTL-12): a 4-bit counter compared with the duty code, and the two
// gate-drive enables registered so that one turns on a clock cycle after the other turned off.
module pwm_dt (
    input wire clk,
    input wire rst_n,
    input wire [3:0] duty,
    output reg hs_on,
    output reg ls_on
);
    reg [3:0] count;
    reg pwm_q;
    wire pwm = count < duty;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            count <= 4'd0;
            pwm_q <= 1'b0;
            hs_on <= 1'b0;
            ls_on <= 1'b0;
        end else begin
            count <= count + 4'd1;
            pwm_q <= pwm;
            hs_on <= pwm & pwm_q;
            ls_on <= ~pwm & ~pwm_q;
        end
    end
endmodule
