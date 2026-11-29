// A 15-to-4 thermometer encoder with registered input and output.
module thermometer (
    input wire clk,
    input wire [14:0] thermometer_in,
    output reg [3:0] code
);
    reg [14:0] samples;
    reg [3:0] encoded;
    integer bit_index;

    always @* begin
        encoded = 0;
        for (bit_index = 0; bit_index < 15; bit_index = bit_index + 1)
            if (samples[bit_index])
                encoded = bit_index[3:0] + 4'd1;
    end

    always @(posedge clk) begin
        samples <= thermometer_in;
        code <= encoded;
    end
endmodule
