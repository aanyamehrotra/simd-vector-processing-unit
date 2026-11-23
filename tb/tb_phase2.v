`timescale 1ns/1ps

module phase2_driver #(parameter SCALAR = 0, VECTORS = 64) (
    output reg finished = 0,
    output integer resident_cycles,
    output integer host_cycles,
    output reg [31:0] chain_result
);
    localparam LATENCY = SCALAR ? 5 : 2;
    reg clk = 0;
    reg reset = 1, start = 0, host_write_enable = 0;
    reg [2:0] opcode = 0;
    reg [1:0] src_b = 0, host_write_addr = 0;
    reg [31:0] host_write_data = 0;
    wire [31:0] host_read_data;
    wire busy, done;
    integer cycle = 0;
    integer i, first_edge, accepted_edge, completed_edge, load_edge;
    reg [31:0] expected, left, right;
    reg [31:0] constants [1:3];

    always #5 clk = ~clk;
    always @(posedge clk) cycle <= cycle + 1;

    generate
        if (SCALAR) begin : serial_core
            scalar_top dut (
                .clk(clk), .reset(reset), .start(start), .opcode(opcode),
                .src_a(2'd0), .src_b(src_b), .dst(2'd0),
                .host_write_enable(host_write_enable),
                .host_write_addr(host_write_addr), .host_write_data(host_write_data),
                .host_read_addr(2'd0), .host_read_data(host_read_data),
                .busy(busy), .done(done)
            );
        end else begin : parallel_core
            simd_top dut (
                .clk(clk), .reset(reset), .start(start), .opcode(opcode),
                .src_a(2'd0), .src_b(src_b), .dst(2'd0),
                .host_write_enable(host_write_enable),
                .host_write_addr(host_write_addr), .host_write_data(host_write_data),
                .host_read_addr(2'd0), .host_read_data(host_read_data),
                .busy(busy), .done(done)
            );
        end
    endgenerate

    function [31:0] reference_result;
        input [31:0] a, b;
        input [2:0] op;
        integer lane, x, y, value;
        begin
            for (lane = 0; lane < 4; lane = lane + 1) begin
                x = (a >> (8 * lane)) & 255;
                y = (b >> (8 * lane)) & 255;
                case (op)
                    0: value = (x + y) % 256;
                    1: value = (x + 256 - y) % 256;
                    2: value = x & y;
                    3: value = x | y;
                    4: value = x < y;
                    default: value = 0;
                endcase
                reference_result[lane * 8 +: 8] = value[7:0];
            end
        end
    endfunction

    task load_register;
        input [1:0] addr;
        input [31:0] value;
        output integer edge_number;
        begin
            @(negedge clk);
            if (busy !== 1'b0) $fatal(1, "Host write while busy");
            host_write_enable = 1;
            host_write_addr = addr;
            host_write_data = value;
            @(posedge clk); #1;
            edge_number = cycle;
            host_write_enable = 0;
        end
    endtask

    task issue_and_check;
        input [1:0] rhs;
        input [2:0] op;
        input [31:0] result;
        output integer issued, completed;
        integer offset;
        begin
            @(negedge clk);
            if (busy !== 1'b0) $fatal(1, "Instruction issued while busy");
            src_b = rhs;
            opcode = op;
            start = 1;
            @(posedge clk); #1;
            issued = cycle;
            if ({busy, done} !== 2'b10) $fatal(1, "Request was not accepted");
            start = 0;
            for (offset = 1; offset < LATENCY; offset = offset + 1) begin
                @(posedge clk); #1;
                if ({busy, done} !== 2'b10) $fatal(1, "Early completion");
            end
            @(posedge clk); #1;
            completed = cycle;
            if ({busy, done} !== 2'b01 || host_read_data !== result)
                $fatal(1, "%m step %0d op %0d expected %h got %h",
                       i, op, result, host_read_data);
        end
    endtask

    initial begin
        @(posedge clk); #1;
        reset = 0;

        // Read-after-write dependency on the preceding result.
        constants[1] = 32'h7f80ff01;
        constants[2] = 32'h2af055aa;
        constants[3] = 32'hbe1703fc;
        expected = 32'hff00807e;
        load_register(0, expected, load_edge);
        for (i = 1; i <= 3; i = i + 1)
            load_register(i, constants[i], load_edge);
        for (i = 0; i < VECTORS; i = i + 1) begin
            expected = reference_result(expected, constants[1 + i % 3], i % 5);
            issue_and_check(1 + i % 3, i % 5, expected, accepted_edge, completed_edge);
            if (i == 0) first_edge = accepted_edge;
        end
        chain_result = host_read_data;
        resident_cycles = completed_edge - first_edge;
        if (resident_cycles != VECTORS * (LATENCY + 1) - 1)
            $fatal(1, "Unexpected dependent batch timing");

        // Two new host operand writes and one instruction per vector.
        for (i = 0; i < VECTORS; i = i + 1) begin
            left = 32'hff00807e ^ (32'h0103070b * i);
            right = 32'h0181ff83 + (32'h07130905 * i);
            load_register(0, left, load_edge);
            if (i == 0) first_edge = load_edge;
            load_register(1, right, load_edge);
            expected = reference_result(left, right, i % 5);
            issue_and_check(1, i % 5, expected, accepted_edge, completed_edge);
        end
        host_cycles = completed_edge - first_edge;
        if (host_cycles != VECTORS * (LATENCY + 3) - 1)
            $fatal(1, "Unexpected host-loaded batch timing");
        finished = 1;
    end
endmodule

module tb_phase2;
    localparam VECTORS = 64;
    wire simd_finished, scalar_finished;
    wire [31:0] simd_result, scalar_result;
    wire signed [31:0] simd_resident, scalar_resident, simd_host, scalar_host;
    integer report_file;

    phase2_driver #(0, VECTORS) simd_run (
        simd_finished, simd_resident, simd_host, simd_result
    );
    phase2_driver #(1, VECTORS) scalar_run (
        scalar_finished, scalar_resident, scalar_host, scalar_result
    );

    initial begin
        wait (simd_finished && scalar_finished);
        if (simd_result !== scalar_result) $fatal(1, "Final accumulators differ");
        report_file = $fopen("build/phase2_workloads.csv", "w");
        if (!report_file) $fatal(1, "Cannot create Phase II benchmark CSV");
        $fdisplay(report_file, "workload,vectors,elements,simd_cycles,scalar_cycles");
        $fdisplay(report_file, "resident_chain,%0d,%0d,%0d,%0d",
                  VECTORS, 4 * VECTORS, simd_resident, scalar_resident);
        $fdisplay(report_file, "host_loaded,%0d,%0d,%0d,%0d",
                  VECTORS, 4 * VECTORS, simd_host, scalar_host);
        $fclose(report_file);
        $display("Resident chain %0d/%0d cycles, final accumulator %08h",
                 simd_resident, scalar_resident, simd_result);
        $display("Host-loaded batch %0d/%0d cycles", simd_host, scalar_host);
        $display("PASS tb_phase2: %0d vector completions checked per architecture", 2 * VECTORS);
        $finish;
    end

    initial begin
        #20000;
        $fatal(1, "Phase II benchmark timed out");
    end
endmodule
