// Every word the player reads.
export const COPY = {
  title: 'One More Dent', tagline: 'Park it. Dent it. Park it again.',
  play: 'Drive', resume: 'Keep driving', next: 'Next street', again: 'Try again', replay: 'Drive it again', menu: 'All streets',
  view: { seat: 'Seat view', top: 'Top view' }, sound: { on: 'Sound on', off: 'Sound off' }, restart: 'Restart',
  controls: { keys: 'Arrow keys or WASD drive. Space brakes. V changes view. Q and E glance sideways. L is headlights. R restarts.', touch: 'Turn the wheel with your left thumb. Pedals are on the right. Drag the view to look around.' },
  loading: 'Warming up the engine…',
  error: { title: 'The car would not start', body: 'This game needs WebGL and WebAssembly. Try a current version of Chrome, Edge, Firefox or Safari.', action: 'Try again' },
  beams: { on: 'Lights on', off: 'Lights off' },
  scuff: 'Scuffed. Nobody saw.', hard: 'That was the suspension talking.', slide: 'Sliding. Ease off.', wait: 'They are waiting for you.', nose: 'Right spot, wrong way round.', crooked: 'In, but crooked. Straighten up.', settle: 'Now stop.',
  dents: n => n === 0 ? 'No dents yet' : n === 1 ? '1 dent' : `${n} dents`,
  crash: {
    car: ['That one had an owner.', 'Doors open, hearts close.'], suv: ['You found the SUV.', 'It did not even notice.'], auto: ['The auto was here first.', 'He will want to discuss this.'],
    bike: ['Two wheels, one witness.', 'The bike has fallen. So has the mood.'], cow: ['The cow has right of way.', 'She is fine. She is judging you.'],
    wall: ['The wall did not move.', 'Walls remain undefeated.'], building: ['That is somebody\u2019s shop.', 'Drive-through closed.'], kerb: ['Kerb. Alloy wheels noted.', 'You met the kerb at speed.'],
    pillar: ['Every basement has that pillar.', 'The pillar has seen worse.'], cone: ['The cone gave its life.', 'It was orange and everything.'], tree: ['The tree was not in your blind spot.', 'Leaves on the bonnet.'], bin: ['Bin there.', 'Rubbish parking.'], lamp: ['The street lamp saw it coming.', 'It lit up your mistake.'], brazier: ['That was somebody\u2019s dinner.', 'Now it is a barbecue.'],
    bollard: ['Bollard. Short, but firm.', 'It was yellow for a reason.'],
  },
  crashBody: (n, kmh) => `Dent number ${n}, at ${kmh} km/h. A red cross marks the spot.`,
  noDents: 'no dents',
  won: { park: ['Parked.', 'Handbrake up. Mirrors in.'], reach: ['You are out.', 'Clean exit. Wave politely.'] },
  marks: { clean: 'No scuffs', quick: s => `Under ${s} s`, straight: 'Dead straight', first: 'First try' },
};
