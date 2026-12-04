# Onion security and deploy concerns: review

## Security
1. Flare has an allowlist mechanism. Is there a way we could use that? of course, node admins have to add to their allowlist, and code being allowed in (part of) the vantage6 network doesn't automatically mean it should be allowed in flare nodes. But it would be useful if we can ensure that both see the same 'package' as something to add on their allowlist.
2. This is an issue at a node admin site. using SHA digests (which mitigates this problem I believe) is best practice, but tag-based allowlisting is also allowed by vantage6, doesn't seem like an added risk by onion to me.
3. This would only be possible if the error log has something like `print(data)`, right? That is something a good node dev should never allow in the first place.
4. In a later phase I think we should drop passthrough mode in favor of always relying on a user-defined function (which could then be passthrough, but then it is baked into the image, and therefore must be allowed by nodes, which then inherently accept this outcome)
5. so does the `allowed_images` check happen before we read the image name from the token? if so, that's expected behavior, because then the node config blocks non-allowed images. If not, we might have to figure out how to pull in the allowlist
6. in earlier phases, we had a dockerless mode. is that still an option? at the tradeoff of not being 'exactly' like how a vantage6 node would run the algorithm, it could be an alternative if installing docker is a problem for a specific node
7. this is a vantage6 limitation as far as im aware. for v6 docker images running on flare nodes it might be a problem however, since those don't have a v6 installation.
8. is there a quick, small addition we can make to mitigate this? otherwise its a rather minor issue in my opinion; a node should run on a dedicated machine with no other local user accessing it anyway. or setting up the node on a shared machine is the node admin's responsibility - though we could make his life easier by keeping the directory in the same place as the node itself
9. similarly to 1, is there a way to use flare's allowlist system for this? alternatively, if the code that's running was allowlisted before, I don't think this would be a problem

## Deployment
1. indeed, planned for later
2. need to be verified when we do a real v6 node run
3. we should indeed probably create an onion base image at some point. only need to make sure it doesn't blow up once we start adding more federated learning platforms, but these are considerations for the next stage of development
4. this is fine
5. do this already, probably call the extra 'examples' or something
6. acceptable limitation, grounded in flare's own limitations
7. I believe we should drop the flattening/passthrough modes and expect the user to always bring his own central logic, now that we support that through the decorator. this is probably the next step of development
8. see point 1
9. also solved when we drop the flatten/passthrough/reduce, because then it is on the user to solve this if they deem it an issue
10. is this specifically with our reducer definition? that seems like a duplicate functionality with simply letting a user bring in their own central function. would also be resolved by dropping the flatten/reduce options
11. fine, nobody is using this yet anyway
12. remove the deploy pyproject and set up everything in the main pyproject. I believe the deploy pyproject was made early on during some testing, I think we can group everything properly in the top-level pyproject.
13. why would those fail? doesn't it use the inherited functions from its inheritance? with regards to picking sites, this should definitely be on the agenda for the next step of development

