declare const process: { env: Record<string, string> }

/** The tests read dates as US English writes them ("CST"), whatever this
 * computer's region is. Set before the test processes start: they take their
 * locale from the environment as they do. */
export default function setup() {
  process.env.LC_ALL = 'en_US.UTF-8'
}
