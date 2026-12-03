# One KLayout process, one JSON request per line of stdin.
require "json"

STDOUT.sync = true
STDIN.each_line do |line|
  begin
    job = JSON.parse(line)
    job.fetch("variables").each do |key, value|
      raise ArgumentError, "invalid deck variable" unless key.match?(/\A[a-zA-Z_]\w*\z/)
      eval("$#{key} = value", binding)
    end
    start = Process.clock_gettime(Process::CLOCK_MONOTONIC)
    code = Dir.chdir(File.dirname(job.fetch("variables").fetch("report"))) do
      RBA::Macro.new(job.fetch("deck")).run
    end
    puts "LV_RESULT #{code} #{Process.clock_gettime(Process::CLOCK_MONOTONIC) - start}"
  rescue StandardError => e
    warn "Live DRC worker: #{e.message}"
    puts "LV_RESULT 1 0"
  end
end
