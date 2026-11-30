// Cash transfer at the current quote does not itself change combined equity + cash value.
// Apply the same hypothetical percentage move to all remaining equities only.
export function portfolioImpact(total,delta,price,shock){
 const equity=Math.max(0,total+delta*price)
 return {equity,impact:equity*shock/100,flow:-delta*price}
}
