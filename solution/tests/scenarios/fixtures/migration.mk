migration:
	@test -n "$(NAME)" || (echo "usage: make migration NAME=what_it_does" && exit 1)
	@f=db/migrations/$$(date +%Y%m%d%H%M%S)_$(NAME).sql; printf -- '-- $(NAME)\n' > $$f; echo created $$f
