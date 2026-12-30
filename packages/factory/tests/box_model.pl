# A model for Claude Code in a box, which has Perl and no Python. It answers the first call with a
# call of the tool Read for the file in $ARGV[0], and keeps the call that has the tool's result in
# the file $ARGV[1].
use strict; use IO::Socket::INET;
my $server = IO::Socket::INET->new(Listen => 9, LocalAddr => "127.0.0.1", LocalPort => 4711, ReuseAddr => 1) or die $!;
while (my $client = $server->accept) {
  my ($head, $body) = ("", "");
  while (my $line = <$client>) { $head .= $line; last if $line =~ /^\r?$/ }
  read $client, $body, $1 if $head =~ /content-length: (\d+)/i;
  my ($block, $delta, $why) = ('{"type":"text","text":""}', '{"type":"text_delta","text":"Done."}', "end_turn");
  if ($body =~ /"type":"tool_result"/) { open my $out, ">", $ARGV[1]; print $out $body; close $out }
  elsif ($body =~ /"name":"Read"/) {
    $block = '{"type":"tool_use","id":"toolu_1","name":"Read","input":{}}';
    $delta = qq({"type":"input_json_delta","partial_json":"{\\"file_path\\":\\"$ARGV[0]\\"}"});
    $why = "tool_use";
  }
  my $answer = "";
  for (qq({"type":"message_start","message":{"id":"msg_1","type":"message","role":"assistant","model":"claude-haiku-5-5","content":[],"stop_reason":null,"stop_sequence":null,"usage":{"input_tokens":1,"output_tokens":1}}}),
       qq({"type":"content_block_start","index":0,"content_block":$block}),
       qq({"type":"content_block_delta","index":0,"delta":$delta}),
       qq({"type":"content_block_stop","index":0}),
       qq({"type":"message_delta","delta":{"stop_reason":"$why","stop_sequence":null},"usage":{"output_tokens":1}}),
       qq({"type":"message_stop"})) {
    /"type":"(\w+)"/; $answer .= "event: $1\ndata: $_\n\n";
  }
  print $client "HTTP/1.1 200 OK\r\ncontent-type: text/event-stream\r\nconnection: close\r\ncontent-length: " . length($answer) . "\r\n\r\n$answer";
  close $client;
}
