# The Mathematics of Card Shuffling: From Seven Riffles to Mixing a Large Deck

<!-- BEGIN SPOKEN LECTURE -->

# The Mathematics of Card Shuffling: From Seven Riffles to Mixing a Large Deck

Suppose I hand you a freshly sorted deck of fifty-two cards and ask you to shuffle it. How many times should you riffle it before dealing? There is a famous answer: seven. Now imagine a deck of ninety-nine cards, too large to comfortably riffle all at once. You can hold about fifty cards at a time. How should you divide your effort between shuffling the smaller piles and moving cards from one pile to the other?

These are related questions, but the second is not answered by applying the first one twice. Even if I completely randomize the order of two separate piles, I have not randomized which cards belong to each pile. If all of the lands in a game deck begin in one half, shuffling that half will not put a single land into the other half. We have two different kinds of memory to erase.

We will work through the classical mathematics of a riffle shuffle, then develop the two-pile problem using Bernoulli–Laplace exchange. We will obtain a finite certificate and a matching exchange-count lower bound for one ninety-nine-card model, then change the model itself. The comparison leads to contingency tables, exact allocation by randomized redistribution, and the distinction between a mixing theorem and a cost-optimization problem.

## What does it mean for a deck to be random?

Give every card a distinct label. Even two cards with the same face count as separate physical objects. A deck is a permutation of these labels. With n cards there are n factorial possible orders, and our target is the uniform distribution assigning probability one over n factorial to each order.

Randomness describes a distribution, not the appearance of a single deck. The original sorted arrangement is a perfectly legitimate outcome of a uniform shuffle. Its probability is exactly the same as that of an arrangement that looks thoroughly scrambled. Conversely, a deterministic machine can produce a complicated-looking permutation every time without doing any randomization at all.

To compare a shuffle law with uniform, use total variation distance. For two distributions on a finite set, take the absolute difference of their probabilities at each outcome, add those differences, and divide by two. Equivalently, total variation is the maximum absolute difference between the two probabilities assigned to any event. To see why, gather all outcomes where the first distribution assigns more probability than the second. The sum of their excess probabilities equals the sum of the deficits on the complementary set. This event realizes half the sum of the absolute differences.

That second definition is particularly useful at a card table. An event could concern the top card, the first seven cards, the relative positions of two particular cards, or an entire pattern in the deck. If the total variation distance is at most one thousandth, then every such fixed event has a probability differing from its uniform-deck probability by at most one thousandth. This is an absolute difference in probability, not a relative error guarantee for extremely rare events.

A stochastic shuffle is a Markov kernel: for every starting order it specifies a distribution over resulting orders. If the random permutation of positions is sampled without consulting the identities of the cards, the uniform distribution is stationary. Every fixed permutation of positions preserves uniformity, so a mixture of these permutations does too. Another useful fact is that applying the same Markov kernel to two distributions cannot increase their total variation distance. In particular, another ideal riffle cannot move a distribution farther from the uniform target. It need not strictly improve every possible distribution, but the distance is nonincreasing.

## The Gilbert–Shannon–Reeds riffle

A physical riffle cuts the deck into two packets and interleaves them, preserving the order inside each packet. A mathematical model needs to specify how the cut is chosen and how the interleaving is chosen. The Gilbert–Shannon–Reeds model makes the size of the first packet binomial with parameters n and one half. Conditional on the packet sizes, all order-preserving interleavings are equally likely.

There is a convenient way to produce this law. After the cut, imagine dropping the next card from either packet with probability proportional to the number of cards still in that packet. For a particular interleaving of packets of sizes c and n minus c, multiply those successive probabilities. Each number from c down to one occurs once in the numerator for the first packet, and each number from n minus c down to one occurs once for the other. The denominator is n factorial. The resulting probability is one over n choose c, independent of the chosen interleaving. The binomial probability of the cut then cancels this denominator. Each cut-and-interleaving description has probability one over two to the power n.

There is a more illuminating inverse operation. Label the cards independently with fair zeroes and ones. Gather all the zero-labeled cards first, in their original relative order, and then all the one-labeled cards, also in their original order. This is a stable sort by a binary label. Its distribution on permutations is the inverse of the physical riffle distribution. To see the relationship, take an interleaved deck and mark each card according to which packet it came from. Gathering the marked cards stably into those packets reverses the interleaving. The two descriptions have the same number of equally weighted choices.

The distinction between a permutation and its inverse matters when we calculate the probability of a particular order, but not when we calculate distance to uniform. Inversion merely rearranges the entries of the probability vector. We can therefore work with the inverse riffle, where the combinatorics are much easier.

Take six cards labeled one through six, in order. Suppose their binary labels are one, zero, one, zero, zero, one. A stable binary sort produces the order two, four, five, one, three, six. The cards in each label class retain their order. This is a genuine restriction: not every permutation can be obtained from a single binary stable sort. The probability of an attainable order is not necessarily the same as that of another attainable order, because several assignments of labels may lead to the same result.

## Repeated riffles are one larger sort

Give the cards a second independent binary label and stably sort again. The second label is now the primary sorting key. Among cards with the same second label, the first sort's order survives. In other words, two successive binary sorts are exactly one stable sort by a two-bit label, with the later bit more significant.

The same argument applies to an arbitrary number of independent rounds. After t inverse riffles, every card has an independent uniform label from an alphabet of size two to the power t, and the deck has been stably sorted by that label. This is the a-shuffle description, where a is the size of the alphabet. More generally an a-shuffle followed by a b-shuffle is an a times b shuffle. The later label is the major key and the earlier label the minor key.

This is more than a simulation shortcut. It identifies the whole distribution after repeated riffles and gives us a way to count its probabilities exactly.

There is already an easy upper bound on the distance to uniform. If all the labels are distinct, their sorted order is uniformly random by symmetry. If some labels are equal, the stable sort remembers some of the old order. For any pair of cards, the chance of a tie is one over a. There are n choose two pairs, so the probability that at least one tie occurs is at most n choose two divided by a. Consequently the total variation distance is no larger than that collision bound, or one if the bound exceeds one.

This is an application of coupling. We can break every tie by independent continuous random priorities. Then the complete sorting keys are independent and identically distributed, almost surely distinct, and their order is uniform. On the event that the original labels are all distinct, the tie-breaking priorities change nothing. The two decks agree except possibly when a collision occurs.

Do not confuse this convenient bound with the exact distance. A tied pair does not necessarily create a large observable bias in the resulting permutation distribution. The collision argument charges for every tie, even ones that do very little harm. This is a classical coupling idea associated with the work of David Aldous and Persi Diaconis on shuffling and stopping times. We will use its simplicity later, but first let us see what an exact analysis looks like.

## Counting rising sequences

Write the output of the inverse shuffle as a list of original card positions. A descent occurs when one entry is larger than the next. A rising sequence is a maximal consecutive increasing run. The number of rising sequences is one more than the number of descents.

The order two, four, five, one, three, six has two rising sequences, separated by the descent from five to one. If this order resulted from a stable sort, the assigned labels must be weakly increasing as we read the output list. Furthermore, the labels must increase strictly at each descent. Two cards with the same label would otherwise occur in their original increasing order, contradicting the descent. These conditions are also sufficient: any assignment satisfying them gives precisely the desired order after stable sorting.

Let r be the number of rising sequences. How many sequences of n labels from an alphabet of size a are weakly increasing, with strict increases at those r minus one designated boundaries? Subtract from each label the number of required strict boundaries preceding it. The new sequence is weakly increasing throughout, with the allowed alphabet reduced from a to a minus r plus one symbols. This change is reversible. Counting weakly increasing sequences is the same as counting multisets of size n, or distributing n objects among a minus r plus one categories. Stars and bars gives a plus n minus r choose n possibilities. If a is smaller than r, there are none.

Every assignment of labels to the original cards has probability one over a to the power n. So a particular inverse-shuffle permutation with r rising sequences has probability a plus n minus r choose n, divided by a to the power n. This is the central counting formula in the classical analysis of Dave Bayer and Persi Diaconis, published in 1992. For a forward physical riffle, count rising sequences of the inverse permutation instead.

Notice what happened: out of n factorial possible outputs, all permutations having the same number of rising sequences have the same probability. There are only n possible values of r. If we can count permutations in each class, we can compute the exact total variation distance with n terms rather than n factorial terms.

The class sizes are called Eulerian numbers. Let A of n and d count permutations of n objects with d descents. We can compute a row of these numbers from the preceding row by inserting the new largest element into a permutation of n minus one objects. Inserting it at the end, or in a gap that was already a descent, preserves the number of descents. There are d plus one such slots when the old permutation has d descents. Every other slot adds a descent. For an old permutation with d minus one descents, there are n minus d slots of the second kind. Thus A of n and d equals d plus one times A of n minus one and d, plus n minus d times A of n minus one and d minus one. Start with one permutation of a single object and zero descents.

For three cards the Eulerian counts are one, four, and one. With one binary riffle, the increasing permutation receives probability four eighths, the four permutations with one descent receive one eighth each, and the decreasing permutation receives zero. The uniform law gives one sixth to each of the six permutations. Only the increasing permutation has an excess. Its probability one half exceeds one sixth by one third, so the exact total variation is one third. This is a small example of the same calculation we can use for fifty-two cards.

## What seven riffles actually accomplish

For fifty-two distinct cards we compute the Eulerian row once. For each possible number of rising sequences, multiply the absolute difference between the shuffle probability and one over fifty-two factorial by the corresponding Eulerian number. Sum and divide by two. Set a equal to two to the power of the riffle count.

The results are as follows. After four ideal riffles, the distance is essentially one. After five, it is about zero point nine two four. After six, zero point six one four. After seven, zero point three three four. After eight, zero point one six seven. After nine, zero point zero eight five four. After ten, zero point zero four two nine. After twelve, about zero point zero one zero eight.

Seven is neither perfect randomness nor an optimum in the absence of a cost or error criterion. Indeed, after seven ideal riffles there is still an event whose probability differs from uniform by about one third. It is possible to describe such an event explicitly in terms of the rising-sequence statistic, because the likelihood of a permutation is a decreasing function of its number of rising sequences. Gather the classes with excess probability to get the maximizing event.

The famous seven comes from the sharp transition from very far from uniform to much closer to uniform. In the large-deck analysis the transition is near three halves times the base-two logarithm of the deck size, up to the choice of location within the transition window. This behavior is called cutoff. It describes a family of mixing curves as the number of cards grows, not a discontinuity at the seventh shuffle of a fifty-two-card deck. At a fixed deck size, choose a desired error and evaluate the corresponding curve. If the target is total variation below one tenth, nine ideal riffles suffice; for below one twentieth, ten suffice. The same count cannot be assigned to arbitrary human shuffling techniques.

## A deck you cannot riffle in one piece

Now turn to the larger problem. Evita Nestoridi and Graham White studied the connection between shuffling large decks and the Bernoulli–Laplace urn model. Their 2019 paper is the closest precedent for the practical large-deck question. The Bernoulli–Laplace chain is classical, and later work by Thomas Griffin and collaborators studies unequal urn sizes and color populations. The urn transition, the hypergeometric equilibrium, and the rapid mixing near a critical exchange size belong to that literature. We will use a particular finite, unequal-pile instance and distinguish its mathematical analysis from the project’s effort to formalize and cost physical operations.

Split ninety-nine labeled cards into a left pile of fifty and a right pile of forty-nine. Mark the original left cards mentally in red and the original right cards in blue. There are fifty red cards and forty-nine blue cards, no matter how often we exchange them. A within-pile shuffle changes their order but not their membership in a pile.

Our cross-pile operation is precise. Independently choose a uniformly random subset of k positions from each pile and exchange the selected cards using a fixed pairing rule for the selected positions. Each choice is independent of earlier random choices and of card identities. We will concentrate on k equal to twenty-five. A deterministic cut of twenty-five cards is not this operation: the uniform choice of subsets is an essential hypothesis.

Define X to be the number of red cards in the left pile. Initially X is fifty. Its smallest possible value is one, since the right pile has room for only forty-nine of the fifty red cards. We have compressed ninety-nine factorial deck orders into just fifty states, one through fifty.

At uniformity, the set of cards on the left is a uniformly chosen fifty-element subset of the ninety-nine cards. For exactly x of them to be red, choose x from the fifty red cards and fifty minus x from the forty-nine blue cards. Divide the product by ninety-nine choose fifty. This hypergeometric distribution is the target for X.

Given X equals x, let A be the number of red cards leaving the left pile and B the number of red cards entering from the right pile. A has the hypergeometric distribution for k draws from a population of fifty containing x red cards. B has the hypergeometric distribution for k draws from forty-nine containing fifty minus x red cards. The two draws are independent conditional on the current membership, and their count distributions depend only on x. The new count is x minus A plus B.

This gives an exact Markov chain on fifty states. To compute the transition probability from x to y, sum the product of the two hypergeometric probabilities over all possible numbers leaving and entering for which x minus A plus B equals y. The transition matrix is stochastic, and the hypergeometric target is stationary. Reversibility follows from the symmetry of exchanging two selected subsets: each membership change has the same probability as its reverse. Projecting this reversible membership chain onto X preserves detailed balance. The fact that the count transition does not depend on which particular membership realizes the count is called strong lumpability. It is standard finite Markov-chain theory, not a new property of card shuffling.

## Why exchange twenty-five?

For a general deck of N cards, let the left pile have size m and let m cards be marked red initially. The expected number of red cards leaving the left pile, given x red cards there, is k times x divided by m. The expected number entering is k multiplied by the difference m minus x, divided by the difference N minus m. Subtract the first expectation and add the second to x.

The uniform-deck mean of X is m squared divided by N. Subtract that mean from both sides of the conditional expectation formula. The centered count after one exchange has conditional expectation equal to the previous centered count multiplied by one minus a fraction whose numerator is N times k and whose denominator is m times the difference N minus m.

That multiplier is an eigenvalue of the Markov operator acting on functions of the state. The function is the centered count. Its expectation captures a particular kind of memory of the initial deck. For ninety-nine cards split fifty and forty-nine, the multiplier would be zero at k equal to fifty times forty-nine divided by ninety-nine, approximately twenty-four point seven five. Among integer exchange sizes, twenty-five minimizes its absolute value. At twenty-five the multiplier is negative one over ninety-eight. A positive initial excess is followed, on average, by a small negative excess.

That sounds almost like instant mixing. But an eigenfunction is only one observable. Initially X is fifty, so after the first exchange the number of original-left cards remaining on the left is exactly twenty-five: every outgoing card was red and every incoming card was blue. Its expectation is near the equilibrium mean, but its distribution is a point mass! Under uniformity there is appreciable variation around the mean. The first eigenfunction can nearly forget the initial condition while the distribution retains a great deal of information. That is why minimizing the first eigenvalue magnitude is not, on its own, a theorem about optimal total variation or optimal physical cost.

Here exact matrix calculations help. Starting from complete segregation, the count distribution after one twenty-five-card exchange has total variation about zero point eight four one six from its hypergeometric target. After two exchanges it is about zero point zero zero two four eight four. After three it is about zero point zero zero zero zero two five seven six, or twenty-five point eight millionths. The repository's rational computation gives these values without sampling noise. The two- and three-exchange constants are denoted q two and q three.

The improvement is substantial, but these numbers initially concern X, not ninety-nine factorial orders. How can we know what they tell us about the full deck?

## Membership, order, and uniform fibers

Consider three descriptions of the same deck. First is the full permutation. Second is the set of named cards in its left pile. Third is just the number of red cards in that set. Each successive description forgets information. Total variation can only decrease under such a projection. A small discrepancy in the count does not by itself imply a small discrepancy in the full order.

There is, however, a case where the loss of information is harmless. Suppose two distributions on full decks are both uniform within each fiber of a projection. A fiber is the collection of decks having the same projected value. If both distributions place their respective fiber probabilities uniformly across all the decks in that fiber, then the absolute differences within the fiber sum to the absolute difference of the fiber probabilities. Adding over fibers proves equality of the two total variation distances.

For a specified left membership, the fiber has fifty factorial times forty-nine factorial possible orders. A perfect local reset means that the orders of both piles are chosen independently and uniformly without changing membership. This is a mathematical operation, not a claim that a finite number of real human riffles produces perfection. It makes the deck conditionally uniform in each membership fiber.

There is another symmetry. Starting from complete segregation, uniform subset exchanges do not distinguish among the original red cards or among the original blue cards. Renaming cards within either original group does not change the membership process. All memberships with the same count x can be transformed into one another by such renamings. They therefore have equal probabilities. Under the uniform target this is also true, and the number of possible memberships in that count fiber is fifty choose x times forty-nine choose fifty minus x.

Combining these symmetries with a perfect terminal reset upgrades the count distance to the full-deck distance. There is no assumption that knowing a count uniquely determines a permutation. The proof establishes the required conditional laws. In the project's formal development the fiber cardinalities, uniform disintegration and the physical membership exchange law are substantive theorems, not unproved premises of the final certificate.

For an arbitrary deterministic starting deck, simply mark the cards that start on its left. The choice of starting permutation is a relabeling of the reference configuration. The position-based kernels commute with such relabeling, and the uniform target is unchanged. The full-deck distances are consequently the same for every deterministic start.

## Why one final local reset is enough

Call the uniform subset exchange kernel S, and call the perfect local reset kernel H. Read compositions in execution order, so S followed by H is one ideal round. The first key observation is that the membership transition produced by S depends on which cards are in each pile, not on their internal order. Choosing a uniform subset of positions picks a uniform subset of the cards currently occupying the pile, regardless of their arrangement. Consequently inserting any membership-preserving shuffle before S cannot alter the resulting membership law.

After applying H to the output, even the remaining internal order has been erased. Thus H followed by S followed by H is the same kernel as S followed by H. This is an absorption identity. Apply it repeatedly: three exchanges with a perfect local reset after every exchange give the same final distribution as three exchanges followed by one perfect local reset. The intermediate resets do no useful work in this model. That qualification matters: when a cut moves predetermined positions instead of uniformly sampled subsets, the order before the cut can determine which cards are moved.

This is a striking kind of optimization. It does not require one to know all the entries of the full-deck transition matrix. It comes from an identity between stochastic operations. With just three uniform twenty-five-position exchanges and a final perfect reset, the total variation to uniform over all ninety-nine factorial permutations is bounded by q three, for every starting deck. But the perfect reset is not yet a finite riffle protocol.

## Replacing perfection by finite riffles

Return to our collision argument. If a pile of size m is stably sorted using independent uniform labels from an alphabet of size a, its distance from the uniform order on that pile is at most m choose two divided by a. For two piles, use independent labels on both, and couple each to its own uniform order. The probability of a failure anywhere is at most the sum of the two bounds. There are twelve hundred twenty-five pairs of cards in the fifty-card pile and eleven hundred seventy-six pairs in the forty-nine-card pile.

We also need the direction of the permutation to be consistent. The stable sort produces an order of old positions; the map assigning each old position its new rank is its inverse. Applying the rank map instead of the sorted order would specify a different physical operation. In the project the finite deck law is orientation-corrected before comparing it with the perfect reset. Inverting both permutation laws preserves their total variation distance, and the uniform permutation law is invariant under inversion. The collision bound therefore survives this correction.

Suppose the finite terminal kernel F is within delta of H on every starting deck. For any input distribution, its two outputs under F and H are also within delta. This follows by averaging the row differences with the input probabilities and applying the triangle inequality. Now apply another triangle inequality: the discrepancy of the finite protocol from uniform is at most q three plus delta. We pay the finite-reset error once, because we only perform the final reset once.

Here is an established certificate. Perform three independent uniform exchanges of twenty-five selected positions from each of the two piles. Then use independent uniform twenty-two-bit stable-sort labels on the left and twenty-one-bit labels on the right. By the product-alphabet identity these label lengths correspond to twenty-two and twenty-one ideal binary inverse riffles, respectively; the orientation-corrected stable-sort kernel is the specific law in the certificate. For a single pile, the corresponding classical forward-riffle law has the same distance to uniform. There are no required local riffles between the three exchanges. The error bound is q three plus twelve hundred twenty-five divided by two to the power twenty-two, plus eleven hundred seventy-six divided by two to the power twenty-one. That is less than zero point zero zero zero eight seven nine, and in particular strictly less than one thousandth.

With twenty-two bits on both piles, the bound is about zero point zero zero zero five nine eight. These are sufficient budgets obtained from a union bound, not the exact errors of the finite protocol. They are deliberately conservative. They do not imply that forty-three local binary riffles are necessary, nor that this schedule minimizes elapsed shuffling time. The theorem establishes a finite upper bound for an explicitly specified probability model.

## Can two exchanges ever suffice?

We can also prove a lower bound, and this is where the two kinds of randomization become especially useful. Consider any finite schedule of the same uniform twenty-five-position exchanges and arbitrary membership-preserving shuffle kernels within the two fixed piles. The schedule may put local shuffles before, between, or after exchanges. The only way that the membership can change is through one of the prescribed exchanges. Applying an extra perfect local reset at the end removes all surviving order differences without changing membership. The result is exactly the ideal membership process with a uniform order conditional on membership, just as in the ideal rounds above.

Since applying H cannot increase distance to uniform, the ideal result is a lower bound on the distance of the original schedule. With two exchanges the ideal distance is q two, about zero point zero zero two four eight four. This already exceeds one thousandth. With one exchange the ideal distance cannot be smaller: another ideal round preserves uniformity and cannot increase distance. With no exchanges the original left membership remains fixed, while uniformity requires a uniformly chosen membership among ninety-nine choose fifty possibilities. That distance is one minus the reciprocal of ninety-nine choose fifty, very close to one.

Hence no schedule in this class using at most two exchanges can achieve the one-thousandth full-deck target from a deterministic start. Three are necessary, and the finite terminal protocol establishes that three are sufficient. The minimum exchange count has been resolved for this class. It is not a lower bound for all possible methods of shuffling ninety-nine cards. In particular, it says nothing about a protocol that samples its exchange size from a distribution. A different operation, a different pile layout, a different exchange size, or an already randomized initial distribution can change the problem.

## One exchange with a random size

Let us make a small change to the model. Instead of fixing the number of cards exchanged, sample it before the exchange. This does not contradict the lower bound we just proved. It is a different operation.

Suppose the left pile contains a set S of m cards and the remaining pile contains N minus m cards. Our target left membership is a uniformly chosen m-element set T. The number of cards that must leave S is the size of S minus T, which is also the number entering from outside S. Call that number k. There are m choose k possible outgoing subsets and N minus m choose k possible incoming subsets. Their product is the number of target sets at exchange distance k. In fact, every target in that class determines exactly one outgoing and one incoming subset.

Choose k with probability proportional to that product. The denominator is N choose m, since every possible target membership belongs to exactly one exchange-distance class. Then choose the outgoing and incoming subsets independently and uniformly, conditional on k. A particular target T is obtained with probability equal to the probability of its class times the reciprocal of the class size. The class sizes cancel, leaving one over N choose m for every target. The left membership is exactly uniform after one such exchange, from any starting membership. A perfect terminal reset then makes the entire deck uniform.

Notice that this distribution includes zero. Simply choosing k uniformly, or always choosing k near its mean, would not give the same result. For the fifty and forty-nine split the mean exchange size is fifty times forty-nine divided by ninety-nine, about twenty-four point seven five, and the standard deviation is about two and a half. The distribution matters even though its mean is close to the fixed size we used earlier.

Picking arbitrary subsets by hand may be expensive. There is another implementation of the ideal allocation argument. First perfectly randomize the order within both piles. Sample k independently with the same weights. Move a fixed block of k positions from each pile to the other, for instance by concatenating the piles, rotating by k, and splitting at fifty again. The initial local randomization makes the identities in those positions uniformly sampled subsets. After the transfer, perfectly randomize within the new piles. The ideal output is uniform. Unlike the independent subset exchange, this fixed-position cut needs the pre-reset as well as the post-reset for the argument. A random cut alone is not a uniform shuffle.

These are elementary counting constructions explored in the project's recent literature handoff. We can prove their ideal probability laws here, but the general deterministic redistribution and finite physical cost certificates are still formalization targets in the supplied revision. The random integer sampler, the cut, and the local shuffles are separate costs and assumptions. An external random number generator is not free, and a uniformly sampled integer cannot be replaced by a biased estimate of the cut size.

## More than two piles: Fisher–Yates tables

The counting argument has a general form. Imagine several original piles, and color every card according to its original pile. Now divide the deck into new piles, possibly of different sizes. Make a table whose entry in row i and column j is the number of cards from original pile i that end up in destination pile j. The row sums are the original pile sizes; the column sums are the destination capacities. With two piles the count we studied earlier determines the whole two-by-two table.

How likely is a particular table under a uniform deck? For each original color, choose which named cards of that color go to each destination. The number of ways is the factorial of the original color population divided by the product of the factorials of its cell counts. Multiply those multinomial counts over the colors. For each such allocation, order the cards in each destination pile in as many ways as its capacity factorial. Divide the result by N factorial. This gives the product of all row factorials and all column factorials, divided by N factorial times the product of the cell factorials.

This is the classical Fisher–Yates distribution on contingency tables. It is not uniform over tables. For example, divide four named cards into two original piles of two, and consider destinations also of size two. There are three possible tables, indexed by how many original-left cards finish on the left. Their probabilities are one sixth, four sixths, and one sixth. The middle table has more realizations as named-card allocations than either extreme. Do not confuse this distribution with the Fisher–Yates algorithm for sampling a uniform permutation.

There is also a group-theoretic description. Permuting positions inside the original piles and permuting positions inside the destination piles give two subgroups of the symmetric group. The table records the equivalence class obtained by allowing both sorts of permutations. Such a class is called a double coset. Diaconis and Mackenzie Simper developed the correspondence in their 2022 paper on statistical enumeration by double cosets. Simper's 2024 paper studies the table chain induced by random transpositions of positions. Choosing two positions uniformly with replacement and swapping them defines a chain including holds, with the Fisher–Yates stationary law. This is the direct mathematical predecessor of the project's global histogram-swap kernel. A fixed pair of piles exchanging a prescribed number of cards is a different kernel, even though the same table-counting and reversible-lumping machinery is useful.

The project reconstructs these established counting and quotient results in Lean. One can also use the table law to design a more general redistribution. Sample the table with its Fisher–Yates probability, randomize within the original piles, transfer predetermined blocks according to the table, and randomize within the destinations. Conditional on the table, the original-color cards are uniformly assigned to the corresponding destination cells, by symmetry of the original local permutations. After the final reset, the conditional ordered-deck law is uniform over all decks with that table. Mixing those conditional laws with their correct table probabilities gives a uniform deck. The two-pile random-size cut is a special case. This is a constructive application of the classical table counting, not a claim that the contingency-table theory itself is new. The full arbitrary-pile operational theorem is a stated target in the current proof handoff, rather than a completed Lean certificate.

## Sharper local errors and the cost problem

Return to finite riffles. The collision estimate is easy to formalize and useful for certificates, but we already have an exact way to compute the single-pile error. For two independent local riffles we can do better than adding their individual total variations. Under the uniform reference law, assign each permutation its likelihood ratio: its shuffle probability divided by its uniform probability. The joint ratio for independent piles is the product of their two ratios. The exact product total variation is half the uniform expectation of the absolute difference between that product and one. Each likelihood ratio depends only on its pile's descent count, so two Eulerian rows suffice. No enumeration of ninety-nine factorial permutations is involved.

The exact rational computations in the new research snapshot give a useful comparison. Three fixed twenty-five-card uniform subset exchanges followed by sixteen ideal local binary riffle equivalents on each pile have a sufficient full-deck bound of about zero point zero zero zero nine zero five. This comes from adding the exact local product error to q three, not from claiming to know the exact full-protocol error. It improves the sufficient count of local riffles from forty-three to thirty-two. The forty-three count is itself optimal for the earlier collision-sum criterion with exactly three exchanges, but the sharper bound demonstrates why that is not a lower bound on actual local riffle counts.

If the exchange size is randomized with the exact weights above and the subsets are selected uniformly, the same sixteen and sixteen local budget has no allocation residual. The bound is about zero point zero zero zero eight seven nine. For the randomized contiguous cut, both pre- and post-shuffle errors must instead be charged. Seventeen ideal local riffles on each pile before the cut, and seventeen on each pile afterward, give a sufficient error below one thousandth under the stated independent ideal laws. And if handling all ninety-nine cards at once is feasible, seventeen ideal full-deck riffles have exact total variation about zero point zero zero zero eight six two. These are model calculations, not measured human performance or completed formal certificates for the new candidate protocols.

We therefore have several different ways to spend time: local riffles of different pile sizes, uniform subset selection, contiguous transfers, drawing an independent random size, and perhaps a full-deck shuffle. A useful optimizer must specify its allowed operations, their laws, the cost of each operation, and its error tolerance. It must distinguish a conservative sufficient bound from an exact probability, and a minimum over a bounded search family from an unrestricted optimum. Human riffles can be biased or clumpy; the costs and discrepancies of those operations are empirical questions. The project's open task is to connect mathematically specified physical operations, exact or rigorously bounded finite-deck total variation, and measured or stated costs. The classical mathematics is the foundation of that task, not a novelty claim.

<!-- END SPOKEN LECTURE -->

## Mathematical companion (not narrated)

### 1. Exact GSR law

Write \(U_n\) for the uniform distribution on \(S_n\) and \(R_a\) for the stable sort by independent uniform labels in \(\{0,\ldots,a-1\}\). Composition is in execution order: \(R_aR_b=R_{ab}\), with the second key more significant. The usual physical forward riffle has inverse permutation law. Inversion is a bijection preserving \(U_n\) and TV.

For an inverse-sort output permutation \(\sigma\) in one-line order, let \(r(\sigma)=1+\#\{i:\sigma_i>\sigma_{i+1}\}\). Then

\[
Q_a(\sigma)=a^{-n}\binom{a+n-r(\sigma)}{n}.
\]

The binomial is zero if \(a<r(\sigma)\). The Eulerian recurrence is

\[
A(n,d)=(d+1)A(n-1,d)+(n-d)A(n-1,d-1),\qquad A(1,0)=1,
\]

with out-of-range terms zero. Consequently

\[
d_{\mathrm{TV}}(Q_{2^t},U_n)=\tfrac12\sum_{d=0}^{n-1} A(n,d)\left|\frac{\binom{2^t+n-d-1}{n}}{2^{tn}}-\frac1{n!}\right|.
\]

The maximizing positive-excess event consists of the rising-sequence classes whose per-permutation mass exceeds \(1/n!\). For the forward shuffle, use the same event on the inverse permutation.

| Ideal binary riffles \(t\) | Exact TV, \(n=52\), rounded |
|---:|---:|
| 4 | 0.999999533 |
| 5 | 0.923732929 |
| 6 | 0.613549597 |
| 7 | 0.334060999 |
| 8 | 0.167158642 |
| 9 | 0.085420193 |
| 10 | 0.042945549 |
| 11 | 0.021502376 |
| 12 | 0.010754893 |
| 13 | 0.005377910 |
| 14 | 0.002689013 |

The collision coupling gives the weaker, simple bound \(d_{\mathrm{TV}}(Q_a,U_n)\le\min(1,\binom n2/a)\). Table computed by exact fractions with `visualizations/shuffleviz/model.py:gsr_tv` from the supplied shufflemath snapshot.

### 2. Bernoulli–Laplace transition and stationarity

For pile sizes \(m,N-m\), \(m\) originally-left cards and \(0\le k\le\min(m,N-m)\), let \(X\) count originally-left cards in the left pile. Its support is \(\max(0,2m-N)\le x\le m\). For independent uniform choices of \(k\) positions in each pile,

\[
P_k(x,y)=\sum_{a,b:x-a+b=y}
\frac{\binom{x}{a}\binom{m-x}{k-a}}{\binom{m}{k}}
\frac{\binom{m-x}{b}\binom{N-2m+x}{k-b}}{\binom{N-m}{k}}.
\]

The hypergeometric stationary law and centered eigenfunction are

\[
\pi(x)=\frac{\binom m x\binom{N-m}{m-x}}{\binom N m},\quad
f(x)=x-\frac{m^2}{N},\quad
P_k f=\left(1-\frac{Nk}{m(N-m)}\right)f.
\]

The exchange membership kernel is uniform over the \(\binom m k\binom{N-m}{k}\) attainable neighboring memberships: the outgoing and incoming subsets can be recovered uniquely from the old and new sets. Symmetry gives reversibility for uniform membership and then for its count projection. At \(N=99,m=50,k=25\), \(\lambda_1=-1/98\). A direct rational calculation yields

| Exchanges | \(d_{\mathrm{TV}}(\delta_{50}P_{25}^t,\pi)\) |
|---:|---:|
| 1 | 0.841615338839 |
| 2 | 0.00248417758708 |
| 3 | 0.0000257596683780 |
| 4 | 0.000000262719118303 |

The exact constants for two and three exchanges are in `docs/findings.md`, `Shufflemath/FiniteDeck/TerminalResetLower.lean:q2`, and `Shufflemath/FiniteDeck/Gate6FiniteGSR.lean:q3` (the latter is an exact rational). The four-exchange count is a Python reference result, not needed in the Lean terminal certificate.

### 3. Uniform-fiber TV identity and terminal reset

If \(p:X\to Y\) is a finite projection and both \(\mu\) and \(\nu\) share the same conditional law \(w_y\) within each nonempty fiber, then

\[
\sum_{x:p(x)=y}|\mu(x)-\nu(x)|=|p_*\mu(y)-p_*\nu(y)|\sum_{x:p(x)=y}w_y(x),
\quad d_{\mathrm{TV}}(\mu,\nu)=d_{\mathrm{TV}}(p_*\mu,p_*\nu).
\]

Uniformity within fibers is a sufficient special case. At fixed count \(x\), the membership fiber has \(\binom{50}{x}\binom{49}{50-x}\) possibilities, and each membership has \(50!49!\) internal orders. Neither the count projection nor its canonical uniform-fiber lift, by itself, describes arbitrary physical shuffle operations.

Let \(S\) be the literal exchange kernel defined by independent uniform choices of 25 positions per pile with a prescribed pairing, and \(H\) the perfect within-pile reset. Write \(L=SH\) (execution order). Since the uniform choice depends on membership, \(HL=L\). Hence for \(t\ge1\), \(S^tH=L^t\). For any deterministic deck \(d\),

\[
d_{\mathrm{TV}}(\delta_dS^3H,U_{99})\le q_3.
\]

More generally let \(F\) be a finite terminal kernel satisfying \(\sup_d d_{\mathrm{TV}}(F(d,\cdot),H(d,\cdot))\le\delta\). Convexity of TV and the triangle inequality give

\[
d_{\mathrm{TV}}(\delta_d S^3F,U_{99})\le q_3+\delta.
\]

For the orientation-corrected finite stable-sort laws of the repository, with independent alphabets \(a_L=2^{t_L},a_R=2^{t_R}\), take

\[
\delta=\frac{1225}{2^{t_L}}+\frac{1176}{2^{t_R}}.
\]

| \((t_L,t_R)\) | Total local binary-sort equivalents | Certified upper budget \(q_3+\delta\) |
|---:|---:|---:|
| (23, 23) | 46 | 0.000311981172589 (rounded) |
| (22, 22) | 44 | 0.000598202676801 (rounded) |
| (22, 21) | 43 | 0.000878582925824 (rounded) |

These are finite label-kernel certificates. The list-level product-label composition theorem identifies independent binary stable sorts with the larger-alphabet stable sort. Do not interpret these statements as a measured human-riffle law, an identification with a deterministic cut, a proof of optimal local riffle counts, or a blanket certification of every physical implementation. The pinned November 28 source now contains the equal/unequal-alphabet per-pile convolution identity and corrected kernel composition (`Gate6Corrected.lean:rhoRoundFiniteCorrectedU_eq_perPilePowConv`, `compPow_rhoRoundFiniteCorrectedU`). An unequal number of local operations is the per-pile law-level statement; a physical costed list of actual left, right and exchange actions is still a separate L1 goal.

For any finite schedule of membership-preserving kernels and these same fixed-size uniform exchange kernels, a final application of \(H\) erases internal order. With one or two exchanges its resulting TV is at least \(q_2>0.001\) (stationarity and contraction); with zero exchanges the projected membership is a point mass at distance \(1-1/\binom{99}{50}\) from uniform membership. Thus three exchanges are necessary and, by the finite certificate, sufficient for the strict \(0.001\) target in this schedule class and for deterministic starts. No broader optimality statement is implied.

### 4. Allocation mixtures and Fisher–Yates tables

For a fixed starting allocation \(S\) of size \(m\), the distance class \(k=|S\setminus T|\) has \(C_k=\binom m k\binom{N-m}k\) members. The classes partition all \(\binom Nm\) possible left allocations, so \(w_k=C_k/\binom Nm\) is normalized. For \(K_k\) the independent uniform subset exchange kernel (including the identity at \(k=0\)),

\[
\sum_k w_k K_k(S,T)=\frac{w_{|S\setminus T|}}{C_{|S\setminus T|}}=\frac1{\binom Nm}.
\]

If the size law is instead \(v\), with the same conditional uniform selections, its allocation TV is exactly \(d_{\mathrm{TV}}(v,w)\), by the common-conditional-law identity. For \(N=99,m=50\), \(E[k]=2450/99\). The mixture needs genuine independent sampling, including the boundary sizes; it is not a uniform draw of the integer \(k\).

Let \(D_k\) be the fixed position rotation by \(k\) of the concatenated deck, resplit at \(m\), and \(D_w=\sum_k w_k D_k\). For \(0\le k\le\min(m,N-m)\), exactly \(k\) positions cross in each direction. The initial reset makes their card identities uniform subsets. Thus, with execution-order composition, \(H D_w H=U_N\), where \(U_N\) now denotes the constant-row uniform kernel. If \(F_{\rm pre},F_{\rm post}\) approximate their respective resets in row TV by \(\delta_{\rm pre},\delta_{\rm post}\), kernel contraction and the triangle inequality give the finite bound \(\delta_{\rm pre}+\delta_{\rm post}\). The fixed-size lower bound in section 3 is irrelevant to this different action class.

For original pile sizes \(n_i\) and destination capacities \(m_j\), a feasible table \(X\) has entries \(X_{ij}\ge0\) and margins \(\sum_jX_{ij}=n_i\), \(\sum_iX_{ij}=m_j\), with both total sizes \(N\). The number of destination allocations with that table is \(\prod_i n_i!/\prod_{ij}X_{ij}!\); each allocation has \(\prod_j m_j!\) orders. The induced law on tables is

\[
\pi(X)=\frac{\prod_i n_i!\prod_j m_j!}{N!\prod_{ij} X_{ij}!}.
\]

It is the Fisher–Yates distribution, equivalently the uniform-permutation law pushed to double cosets of the original and destination within-pile permutation groups. The landed `histogram_fiber_card` and `histogram_stationary_mass` give the corresponding identities for a reachable table witness; this scope is not an assertion of a separately compiled general feasible-margin realization theorem. `signedHist_strong_lumpable`, `histStationary_reversible` and `histStationary_uniform_fiber_lift` reconstruct the classical random-transposition table chain. Fixed-pair \(k\)-exchanges are distinct from global random transpositions; `fixedPairKernel_histObs_mass` gives the two-pile/two-color numerator divided by the subset-choice count (session 144), not a proof of every general multi-pile profile formula.

For a fixed feasible table, send predetermined disjoint sets of original positions to each destination, of sizes \(X_{ij}\). Uniform pre-reset makes each prescribed allocation with table \(X\) occur with probability \(\prod_{ij}X_{ij}!/\prod_i n_i!\), because the compatible original orders number \(\prod_{ij}X_{ij}!\). Uniform post-reset divides by \(\prod_jm_j!\). Thus the conditional full-deck law is uniform over the table fiber. Mixing with \(\pi\) gives uniformity, and using any alternative table law \(v\) gives ideal TV exactly \(d_{\mathrm{TV}}(v,\pi)\). This derivation is a proposed formalization in the November 28 handoff (L2b–L2d); it reuses the existing `multiPile_card` machinery. It is not a newly verified Lean theorem or a novelty assertion.

### 5. Exact local TV and candidate schedules

For independent ideal local GSR laws, define \(L_{n,r}(d)=n!\binom{2^r+n-1-d}{n}/2^{rn}\). Then

\[
E_{m,n}(r,s)=\frac{1}{2m!n!}\sum_{d=0}^{m-1}\sum_{e=0}^{n-1} A(m,d)A(n,e)\left|L_{m,r}(d)L_{n,s}(e)-1\right|.
\]

This is exact **local product** TV, not necessarily exact final TV for a protocol with cross-pile exchanges. The exact single-pile formula is classical; its Lean counting/recurrence/evaluator arc is an L3 target. The exact Python reference calculation in `experiments/literature_model_checks.py` yields the following conditional comparisons. All local rounds are independent ideal GSR laws (or their inverse stable sorts; choose the correct operation orientation). All cross actions have their specified exact laws. The target is strictly below 0.001.

| Action family | Local riffle equivalents | Cross operations | TV value or sufficient upper bound (rounded) | Status at 5852a503f085 |
|---|---:|---:|---:|---|
| Fixed 25 uniform subsets, terminal collision bound | 22+21 | 3 | 0.00087858293 | Lean certificate; scalar collision criterion optimum |
| Fixed 25 uniform subsets, exact local product bound | 16+16 | 3 | 0.00090484 | Exact Python budget plus established perturbation argument; L3 formalization target |
| Random size uniform subsets, exact local product bound | 16+16 | 1 | 0.00087907655 | Derived ideal allocation law and exact Python budget; L2/L3 targets |
| Random size fixed-position cut, pre/post local product bound | (17+17) before and after | 1 | 0.00087907707 | Derived ideal shell and exact Python budget; L2/L3 targets |
| Entire 99-card deck, if feasible | 17 full-deck | 0 | 0.000861710168 (exact single-pile TV) | Classical formula; exact Python value |

The landed scalar criterion `terminalBudget_feasible_iff` says that \(q_3+1225/2^r+1176/2^s<0.001\) iff \(r,s\ge21\) and \(r+s\ge43\). It does not imply 43 is the minimum actual TV schedule. `terminalBinaryProtocol` in `CostCertificate.lean` uses a shared abstract kernel parameter; it is not yet the costed list of distinct exchange and local actions. Compare wall-clock cost only after specifying admissible actions, independent RNG assumptions, operation orientation, and timing costs (including setup, transfers and RNG). The newer pre-cut projection bound and biased/clumpy models in the handoff are future certificate work, not needed for the examples above.

### 6. Worked exercises

1. For \(n=3,a=4\), use Eulerian counts \((1,4,1)\) and the formula to compute TV. **Solution:** the probabilities by class are \(20/64,10/64,4/64\), respectively (per permutation). The sole excess is \(20/64-1/6=7/48\).
2. For the 99-card model, find \(E[X_1]\) and its variance for \(X_0=50,k=25\). **Solution:** \(X_1=25\) almost surely; its variance is zero. A near-stationary mean does not certify a near-stationary law.
3. Suppose local shuffle and exchange costs are constant \(s,x>0\). What cost does the 22+21 certificate give, if each binary sort equivalent is an available local primitive? **Solution:** \(43s+3x\). This is an upper bound on the optimum within that cost model, not a matching cost lower bound.
4. What happens if one performs only arbitrarily many perfect local resets from a fixed initial deck? **Solution:** no membership changes. Its TV to uniform is \(1-1/\binom{99}{50}\), since the distribution is uniform over a single membership fiber.

5. With four cards in two piles of size two, calculate the random exchange-size law. **Solution:** the class sizes for zero, one and two exchanges are 1, 4 and 1; divide by 6. A uniform draw of the exchange size would not give uniform membership.
6. If a fixed-size cut is used without any pre-reset, why does the ideal random-size proof fail? **Solution:** the transferred positions have predetermined identities, not uniform subsets. A final reset cannot repair the nonuniform membership law.

### Sources and proof-status notes

- Dave Bayer and Persi Diaconis, [Trailing the Dovetail Shuffle to its Lair](https://doi.org/10.1214/aoap/1177005705), *Annals of Applied Probability* 2(2), 294–313 (1992). Classical GSR formula and cutoff; bibliography and exposition supplied in `docs/literature.md`, `references.bib`, and the checked visualization model.
- Evita Nestoridi and Graham White, [Shuffling Large Decks of Cards and the Bernoulli–Laplace Urn Model](https://doi.org/10.1007/s10959-018-0807-3), *Journal of Theoretical Probability* 32, 417–446 (2019); [preprint](https://arxiv.org/abs/1606.01437). Idealized large-deck mixing and Bernoulli–Laplace context; the specific finite random-position protocol here is not attributed to that paper.
- Thomas Griffin et al., [Cutoff in the Bernoulli–Laplace Model With Unequal Colors and Urn Sizes](https://arxiv.org/abs/2308.08676) (2023 preprint), especially sections 2 and 4. Unequal-size and unequal-color urn model; the bibliography records the preprint rather than claiming publication status.
- David Aldous and Persi Diaconis, [Shuffling Cards and Stopping Times](https://doi.org/10.1080/00029890.1986.11971821) (1986), section 4, theorem 5. Classical collision and stopping-time perspective.
- John G. Kemeny and J. Laurie Snell, *Finite Markov Chains* (1976 reprint), chapter VI, and L. C. G. Rogers and J. W. Pitman, [Markov Functions](https://doi.org/10.1214/aop/1176994363) (1981). Established lumpability and related Markov-function theory.
- Persi Diaconis and Mackenzie Simper, [Statistical Enumeration of Groups by Double Cosets](https://doi.org/10.1016/j.jalgebra.2021.05.010) (2022), section 5; Mackenzie Simper, [Random Transpositions on Contingency Tables](https://arxiv.org/abs/2208.10700) (2024 journal article), sections 1.1–1.2 and 2.1; Persi Diaconis, Arun Ram and Mackenzie Simper, [Double Coset Markov Chains](https://doi.org/10.1017/fms.2022.106) (2023). Classical Fisher–Yates law, double-coset enumeration, reversible quotients and the direct predecessor of the project's global histogram-swap kernel.
- **Shufflemath source snapshots:** initial lecture used revision `f9c90f1a3988`; this revision is based on the supplied `shufflemath-source-2026-11-28T134553-5-5852a503f085.tar.gz`, Git revision `5852a503f085c8eca3c1a98ab148771f1517ed46`. Both are research source snapshots, not published papers. Read `docs/related_work/2026-11-28-attribution-and-formalization-crosswalk.md`, `2026-11-28-deep-literature-notes.md`, `2026-11-28-finite-model-implications.md`, `docs/planning/proof-strategies/2026-11-28-literature-proof-handoff.md` and companion guides D/E/F. Handoff `docs/agent_handoff.md` reports the successful build through session 144. The two latest commits add planning, bibliography, experiments and proof seeds, not the proposed Lean theorems. Source declarations and reported status were inspected, but Lean was not rebuilt for this lecture.
- Finite kernels and TV: `Shufflemath/Finite.lean`, `Dobrushin.lean`, `Perturbation.lean`; stable-sort composition: `GSR.lean:stableBuckets_comp`, `idealShuffle_comp`; exact classical table: `visualizations/shuffleviz/model.py:gsr_tv`.
- Exchange: `BernoulliLaplaceGeneral.lean`, `BernoulliLaplaceFirstMode.lean`, `BernoulliLaplaceCommanderBridge.lean`, `BernoulliLaplace.lean`, `FiniteDeck/FixedPairExchange.lean:fixedPairAlloc_injective`, `fixedPairKernel_mass`, `fixedPairKernel_eq_uniformOverRange`.
- Fiber lifting: `CommanderFullDeckDisintegration.lean:commander_fiber_counts`, `commander_uniform_disintegration_unconditional`, `two_physical_perfect_exchanges_uniform_unconditional`, `three_physical_perfect_exchanges_uniform_unconditional`; `FiniteDeck/Gate6Corrected.lean:rhoRoundFiniteCorrectedU_tv_le` for the unequal-alphabet bound.
- Terminal certificates: `FiniteDeck/TerminalReset.lean:comp_H_L_eq_L`, `apply_run_S_succ_H_eq_run_L`, `ideal3_anyDeck_tv_le_q3`, `terminal_anyDeck_of_row_bound`, `terminal_22_22_anyDeck`, `terminal_22_21_anyDeck`, `terminal23_anyDeck`. Lower bounds: `FiniteDeck/TerminalResetLower.lean:general_schedule_tv_gt_thousandth`, `zero_exchange_schedule_tv_gt_thousandth`. These declarations are in the imported library at the pinned revision. Proof/build status is reported by the supplied repository, not a new Lean build performed for this lecture.
- General table machinery: `FiniteDeck/MultiPileFiber.lean:multiPile_card`, `HistogramCounts.lean:histogram_fiber_card, histogram_stationary_mass`, `HistogramKernel.lean:signedHist_strong_lumpable, histStationary_reversible, histStationary_uniform_fiber_lift`, `FixedPairQuotient.lean:fixedPairQuotient_uniform_fiber_lift`, `ExchangeFiber.lean:fixedPairKernel_histObs_mass`. The crosswalk attributes these families to the established literature above; exact physical redistribution and sharper local evaluation are separate L2/L3 objectives.
- New finite budget computations: `experiments/literature_model_checks.py:exchange_weights, verify_exchange, verify_random_cut, product_tv, single_tv, fixed_exchange_tv`; `dev/inkling-hints/2026-11-28-literature/RedistributionSeeds.lean` and `ExactGSREvalSeeds.lean` are candidate proofs, not compiled library results. `CostCertificate.lean:terminalBudget_feasible_iff, terminalBudget_min_riffle_count` covers the collision-bound surrogate only.

### Further reading (Wikipedia)

- [Gilbert–Shannon–Reeds model](https://en.wikipedia.org/wiki/Gilbert%E2%80%93Shannon%E2%80%93Reeds_model)
- [Total variation distance of probability measures](https://en.wikipedia.org/wiki/Total_variation_distance_of_probability_measures)
- [Hypergeometric distribution](https://en.wikipedia.org/wiki/Hypergeometric_distribution) and [urn problem](https://en.wikipedia.org/wiki/Urn_problem)
- [Contingency table](https://en.wikipedia.org/wiki/Contingency_table) and [double coset](https://en.wikipedia.org/wiki/Double_coset)
- [Fisher–Yates shuffle](https://en.wikipedia.org/wiki/Fisher%E2%80%93Yates_shuffle) (uniform-permutation algorithm, not the Fisher–Yates table distribution).
